import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from app.llm.base import LLMError
from app.storage.reviews import ReviewJob, ReviewStatus, ReviewVersion
from app.workflows.review_graph import build_review_graph
from app.workflows.review_worker import ReviewWorker
from tests.fakes import FakeAnswer, FakeCall, FakeLLM
from tests.test_api import by_agent


class MemoryRepository:
    def __init__(self, count: int = 1) -> None:
        now = datetime.now(UTC)
        self.jobs = {
            review_id: ReviewJob(review_id, "queued", 1, now, now)
            for review_id in (uuid4() for _ in range(count))
        }
        self.locked: set[UUID] = set()

    async def pending_reviews(self) -> list[UUID]:
        return [job.id for job in self.jobs.values() if job.status in ("queued", "running")]

    @asynccontextmanager
    async def lock_review(self, review_id: UUID) -> AsyncIterator[bool]:
        if review_id in self.locked:
            yield False
            return
        self.locked.add(review_id)
        try:
            yield True
        finally:
            self.locked.remove(review_id)

    async def get_review(self, review_id: UUID) -> ReviewJob | None:
        return self.jobs.get(review_id)

    async def list_versions(self, review_id: UUID) -> list[ReviewVersion]:
        return [ReviewVersion(review_id, 1, "Draft.", "writer", self.jobs[review_id].created_at)]

    async def transition(
        self, review_id: UUID, *, expected: ReviewStatus, status: ReviewStatus
    ) -> bool:
        job = self.jobs[review_id]
        if job.status != expected:
            return False
        self.jobs[review_id] = replace(job, status=status)
        return True


async def wait_until(ready: Callable[[], bool]) -> None:
    async with asyncio.timeout(5):
        while not ready():
            await asyncio.sleep(0.01)


async def test_worker_limits_concurrent_jobs_and_completes_them() -> None:
    repository = MemoryRepository(3)
    release = asyncio.Event()

    async def respond(call: FakeCall) -> FakeAnswer:
        await release.wait()
        return await by_agent(call)

    llm = FakeLLM(responder=respond)
    worker = ReviewWorker(
        repository, build_review_graph(llm, checkpointer=InMemorySaver()), concurrency=2
    )
    async with worker.run():
        await wait_until(lambda: len(llm.calls) == 4)
        assert [job.status for job in repository.jobs.values()].count("running") == 2
        assert [job.status for job in repository.jobs.values()].count("queued") == 1
        release.set()
        await wait_until(
            lambda: all(job.status == "waiting_for_editor" for job in repository.jobs.values())
        )

    assert len(llm.calls) == 6


async def test_restart_resumes_pending_step_without_repeating_completed_agent() -> None:
    repository = MemoryRepository()
    [review_id] = repository.jobs
    saver = InMemorySaver()
    config: RunnableConfig = {"configurable": {"thread_id": str(review_id)}}

    async def fail_style(call: FakeCall) -> FakeAnswer:
        if "grammar, spelling and punctuation" in call.prompt:
            return await by_agent(call)
        async with asyncio.timeout(5):
            while True:
                checkpoint = await saver.aget_tuple(config)
                if checkpoint and any(
                    channel == "grammar_result" for _, channel, _ in checkpoint.pending_writes or []
                ):
                    raise RuntimeError("Simulated interruption")
                await asyncio.sleep(0.01)

    first_llm = FakeLLM(responder=fail_style)

    # Seed the checkpoint by interrupting one of two parallel model steps.
    first_graph = build_review_graph(first_llm, checkpointer=saver)
    await repository.transition(review_id, expected="queued", status="running")
    with pytest.raises(RuntimeError, match="Simulated interruption"):
        await first_graph.ainvoke({"article": "Draft."}, config, durability="sync")

    llm = FakeLLM(responder=by_agent)
    graph = build_review_graph(llm, checkpointer=saver)
    worker = ReviewWorker(repository, graph, concurrency=1)
    async with worker.run():
        await wait_until(lambda: repository.jobs[review_id].status == "waiting_for_editor")

    assert len(first_llm.calls) == 2
    assert len(llm.calls) == 1
    assert "style and editorial quality" in llm.calls[0].prompt
    assert "response" in (await graph.aget_state(config)).values


async def test_worker_finalizes_a_completed_checkpoint_without_model_calls() -> None:
    repository = MemoryRepository()
    [review_id] = repository.jobs
    saver = InMemorySaver()
    await repository.transition(review_id, expected="queued", status="running")
    graph = build_review_graph(FakeLLM(responder=by_agent), checkpointer=saver)
    await graph.ainvoke(
        {"article": "Draft."}, {"configurable": {"thread_id": str(review_id)}}, durability="sync"
    )

    llm = FakeLLM()
    worker = ReviewWorker(repository, build_review_graph(llm, checkpointer=saver), concurrency=1)
    async with worker.run():
        await wait_until(lambda: repository.jobs[review_id].status == "waiting_for_editor")
    assert llm.calls == []


async def test_worker_marks_model_failure_and_releases_job_lock() -> None:
    repository = MemoryRepository()
    [review_id] = repository.jobs
    llm = FakeLLM([LLMError("model unavailable"), LLMError("model unavailable")])
    worker = ReviewWorker(
        repository, build_review_graph(llm, checkpointer=InMemorySaver()), concurrency=1
    )
    async with worker.run():
        await wait_until(lambda: repository.jobs[review_id].status == "failed")
    assert not repository.locked
