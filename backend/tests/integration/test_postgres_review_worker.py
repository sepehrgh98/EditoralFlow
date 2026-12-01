import asyncio
from pathlib import Path

import pytest

from app.storage.checkpoints import open_review_checkpointer
from app.storage.reviews import ReviewRepository
from app.workflows.review_graph import build_review_graph
from tests.fakes import FakeLLM
from tests.test_api import by_agent, client_with

pytestmark = pytest.mark.integration


async def test_startup_worker_picks_up_jobs_and_reuses_finished_checkpoints(
    database_url: str, tmp_path: Path
) -> None:
    repository = ReviewRepository(database_url)
    await repository.initialize()
    queued = await repository.create_review("Queued draft.")
    finished = await repository.create_review("A graph that already completed.")
    assert await repository.transition(finished.id, expected="queued", status="running")

    async with open_review_checkpointer(database_url) as saver:
        graph = build_review_graph(FakeLLM(responder=by_agent), checkpointer=saver)
        await graph.ainvoke(
            {"article": "A graph that already completed."},
            {"configurable": {"thread_id": str(finished.id)}},
            durability="sync",
        )

    # Keep this integration test focused on persisted worker state and its FakeLLM calls.
    llm = FakeLLM(responder=by_agent)
    with client_with(llm, database_url=database_url, corpus_path=tmp_path / "missing") as client:
        assert client.get("/health").status_code == 200
        async with asyncio.timeout(5):
            while await repository.pending_reviews():
                await asyncio.sleep(0.02)

    assert len(llm.calls) == 2
    for job in (queued, finished):
        saved = await repository.get_review(job.id)
        assert saved is not None
        assert saved.status == "waiting_for_editor"

    async with open_review_checkpointer(database_url) as saver:
        graph = build_review_graph(FakeLLM(), checkpointer=saver)
        for job in (queued, finished):
            snapshot = await graph.aget_state({"configurable": {"thread_id": str(job.id)}})
            assert not snapshot.next
            assert snapshot.values["response"].grammar_result.score == 85


async def test_repository_job_lock_excludes_other_sessions(database_url: str) -> None:
    repository = ReviewRepository(database_url)
    await repository.initialize()
    job = await repository.create_review("Draft.")
    other = ReviewRepository(database_url)

    async with repository.lock_review(job.id) as locked:
        assert locked
        async with other.lock_review(job.id) as locked_elsewhere:
            assert not locked_elsewhere

    async with other.lock_review(job.id) as locked_after_release:
        assert locked_after_release
