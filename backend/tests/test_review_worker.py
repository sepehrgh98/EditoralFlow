import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver

from app.llm.base import LLMError, LLMOutputError, LLMTransientError
from app.models.editor_decision import RecordedDecision
from app.models.progress import ReviewProgress
from app.models.review import EditorialReviewResponse
from app.storage.reviews import ReviewJob, ReviewStatus, ReviewVersion
from app.workflows.review_graph import build_review_graph
from app.workflows.review_worker import ReviewWorker
from tests.fakes import FakeAnswer, FakeCall, FakeLLM
from tests.test_api import by_agent, client_with


class MemoryRepository:
    def __init__(self, count: int = 1) -> None:
        now = datetime.now(UTC)
        self.jobs = {
            review_id: ReviewJob(review_id, "queued", 1, now, now)
            for review_id in (uuid4() for _ in range(count))
        }
        self.locked: set[UUID] = set()
        self.attempts: dict[UUID, int] = {}
        self.decisions: dict[UUID, list[RecordedDecision]] = {}

    @asynccontextmanager
    async def claim_review(
        self, worker_id: UUID, lease_seconds: float
    ) -> AsyncIterator[ReviewJob | None]:
        for job in self.jobs.values():
            if job.id in self.locked or job.status not in ("queued", "running", "revising"):
                continue
            self.locked.add(job.id)
            self.attempts[job.id] = self.attempts.get(job.id, 0) + 1
            if job.status == "queued":
                job = replace(job, status="running")
                self.jobs[job.id] = job
            try:
                yield job
            finally:
                self.locked.remove(job.id)
            return
        yield None

    async def heartbeat(self, review_id: UUID, worker_id: UUID) -> bool:
        return review_id in self.locked

    async def save_progress(
        self, review_id: UUID, worker_id: UUID, version: int, progress: ReviewProgress
    ) -> bool:
        job = self.jobs[review_id]
        if job.current_version == version and job.status in ("running", "revising"):
            self.jobs[review_id] = replace(job, progress=progress)
            return True
        return False

    async def listen_for_reviews(self, wake: Callable[[], None]) -> None:
        await asyncio.Event().wait()

    async def finish_claim(
        self,
        review_id: UUID,
        worker_id: UUID,
        *,
        status: ReviewStatus | None = None,
        error: str | None = None,
    ) -> None:
        job = self.jobs[review_id]
        if error and self.attempts[review_id] >= 3:
            status = "failed"
        self.jobs[review_id] = replace(
            job, status=status or job.status, last_error=error, progress=None
        )

    async def get_review(self, review_id: UUID) -> ReviewJob | None:
        return self.jobs.get(review_id)

    async def list_decisions(self, review_id: UUID) -> list[RecordedDecision]:
        return self.decisions.get(review_id, [])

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


async def test_worker_marks_unexpected_preparation_failure_and_releases_job_lock() -> None:
    repository = MemoryRepository()
    [review_id] = repository.jobs

    async def broken(_call: FakeCall) -> FakeAnswer:
        raise RuntimeError("Broken step")

    llm = FakeLLM(responder=broken)
    worker = ReviewWorker(
        repository,
        build_review_graph(llm, checkpointer=InMemorySaver(), editorial=True),
        concurrency=1,
    )
    async with worker.run():
        await wait_until(lambda: repository.jobs[review_id].status == "failed")
    assert repository.attempts[review_id] == 3
    assert not repository.locked


@pytest.mark.parametrize(
    ("error", "failures", "expected_attempts", "failed"),
    [
        (LLMTransientError("temporary timeout"), 1, 2, False),
        (LLMTransientError("temporary timeout"), 3, 3, True),
        (LLMOutputError("invalid data"), 1, 1, True),
        (LLMError("model unavailable"), 1, 1, True),
    ],
)
async def test_editorial_worker_retries_only_temporary_failures_and_keeps_other_results(
    error: LLMError, failures: int, expected_attempts: int, failed: bool
) -> None:
    repository = MemoryRepository()
    [review_id] = repository.jobs
    style_attempts = 0

    async def respond(call: FakeCall) -> FakeAnswer:
        nonlocal style_attempts
        if "style and editorial quality" in call.prompt:
            style_attempts += 1
            if style_attempts <= failures:
                raise error
        return await by_agent(call)

    llm = FakeLLM(responder=respond)
    graph = build_review_graph(llm, checkpointer=InMemorySaver(), editorial=True)
    worker = ReviewWorker(repository, graph, concurrency=1)
    async with worker.run():
        await wait_until(lambda: repository.jobs[review_id].status == "waiting_for_editor")

    saved = await graph.aget_state({"configurable": {"thread_id": str(review_id)}})
    response = saved.values["response"]
    assert isinstance(response, EditorialReviewResponse)
    assert style_attempts == expected_attempts
    assert len(llm.calls) == expected_attempts + 2
    assert response.grammar_result is not None
    assert (response.style_result is None) is failed
    assert set(response.failed_sections) == ({"style"} if failed else set())


def test_quick_review_keeps_fail_fast_response_for_model_errors() -> None:
    async def respond(call: FakeCall) -> FakeAnswer:
        if "style and editorial quality" in call.prompt:
            raise LLMTransientError("temporary timeout")
        return await by_agent(call)

    llm = FakeLLM(responder=respond)
    with client_with(llm) as client:
        response = client.post("/review", json={"article": "A quick draft."})

    assert response.status_code == 503
    assert len([call for call in llm.calls if "style and editorial quality" in call.prompt]) == 1
