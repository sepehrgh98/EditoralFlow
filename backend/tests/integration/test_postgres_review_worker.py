import asyncio
from pathlib import Path

import pytest

from app.agents.style_guide import StyleGuideAnswer
from app.llm.base import LLMOutputError
from app.storage.checkpoints import open_review_checkpointer
from app.storage.reviews import ReviewRepository
from app.workflows.review_graph import build_review_graph
from tests.fakes import FakeAnswer, FakeCall, FakeLLM
from tests.test_api import by_agent, client_with
from tests.test_api_fact_check import fact_check_steps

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

    assert len(llm.calls) == 3
    for job in (queued, finished):
        saved = await repository.get_review(job.id)
        assert saved is not None
        assert saved.status == "waiting_for_editor"

    async with open_review_checkpointer(database_url) as saver:
        graph = build_review_graph(FakeLLM(), checkpointer=saver, editorial=True)
        for job in (queued, finished):
            snapshot = await graph.aget_state({"configurable": {"thread_id": str(job.id)}})
            assert bool(snapshot.interrupts) is (job.id == queued.id)
            assert snapshot.values["response"].grammar_result.score == 85

    # A job prepared before the editor pause was added can still be decided.
    using_legacy_job = FakeLLM()
    with client_with(
        using_legacy_job, database_url=database_url, corpus_path=tmp_path / "missing"
    ) as client:
        location = f"/reviews/{finished.id}"
        decision = client.post(
            f"{location}/decision",
            json={"action": "reject", "editor_name": "Dana", "reason": "Needs another draft."},
        )
        assert decision.status_code == 202
        async with asyncio.timeout(5):
            while (rejected := client.get(location).json())["status"] != "rejected":
                assert rejected["status"] != "failed"
                await asyncio.sleep(0.02)
        assert rejected["decisions"] == [decision.json()]
        assert rejected["results"]["grammar_result"]["score"] == 85
    assert using_legacy_job.calls == []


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


async def test_jobs_api_creates_and_reads_a_prepared_postgres_job(
    database_url: str,
) -> None:
    async def respond(call: FakeCall) -> FakeAnswer:
        if call.schema is StyleGuideAnswer:
            raise LLMOutputError("Invalid style result.")
        return await fact_check_steps(call)

    llm = FakeLLM(responder=respond)
    with client_with(llm, database_url=database_url) as client:
        created = client.post("/reviews", json={"article": "Statins cut heart deaths."})
        assert created.status_code == 202
        location = created.headers["Location"]
        async with asyncio.timeout(5):
            while True:
                response = client.get(location)
                assert response.status_code == 200
                detail = response.json()
                if detail["status"] == "waiting_for_editor":
                    break
                await asyncio.sleep(0.02)
        assert detail["version"]["text"] == "Statins cut heart deaths."
        assert detail["results"]["grammar_result"]["score"] == 85
        assert detail["results"]["style_result"] is None
        assert set(detail["results"]["failed_sections"]) == {"style"}
        assert detail["results"]["brief"]["counts"] == {
            "contradicted_claims": 0,
            "claims_needing_review": 0,
            "style_violations": None,
        }
        assert detail["results"]["summary"] == "Inspect the items before approving the draft."
        [claim] = detail["results"]["fact_check_result"]["results"]
        assert claim["verdict"]["citations"][0]["doc_id"] == "101"
        assert client.get("/reviews").json()[0]["id"] == created.json()["id"]
        decision = client.post(
            f"{location}/decision",
            json={
                "action": "approve",
                "editor_name": "Dana",
                "overrides": [
                    {"claim_id": claim["claim"]["id"], "label": "contradicted", "reason": "Audit."}
                ],
            },
        )
        assert decision.status_code == 202
        async with asyncio.timeout(5):
            while (approved := client.get(location).json())["status"] != "approved":
                await asyncio.sleep(0.02)
        assert approved["decisions"] == [decision.json()]
        [original] = approved["results"]["fact_check_result"]["results"]
        assert original["verdict"]["label"] == "supported"
    assert len(llm.calls) == 6
