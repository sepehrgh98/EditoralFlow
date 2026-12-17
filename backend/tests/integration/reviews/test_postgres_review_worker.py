import asyncio
from collections.abc import Collection, Sequence
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command
from psycopg import AsyncConnection

from app.agents.revise import RevisionAnswer
from app.agents.style_guide import StyleGuideAnswer
from app.llm.base import LLMOutputError
from app.memory.findings import ReviewFinding
from app.models.editor_decision import SendBackDecision
from app.storage.checkpoints import open_review_checkpointer
from app.storage.reviews import ReviewRepository
from app.workflows.review_graph import build_review_graph
from evals.fixtures.editor_overrides import export_editor_overrides, load_editor_overrides
from tests.support.api import by_agent, client_with
from tests.support.fact_check import fact_check_steps
from tests.support.fakes import FakeAnswer, FakeCall, FakeLLM
from tests.support.worker_client import client_with_worker

pytestmark = pytest.mark.integration


async def test_api_only_queues_reviews_without_running_model_calls(database_url: str) -> None:
    llm = FakeLLM()
    with client_with(llm, database_url=database_url) as client:
        created = client.post("/reviews", json={"article": "A queued draft."})
        assert created.status_code == 202
        assert client.get(created.headers["Location"]).json()["status"] == "queued"
    assert not llm.calls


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
    with client_with_worker(
        llm, database_url=database_url, corpus_path=tmp_path / "missing"
    ) as client:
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
    with client_with_worker(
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


async def test_attempt_limit_and_error_are_visible_in_the_api(database_url: str) -> None:
    async def broken(_call: FakeCall) -> FakeAnswer:
        raise RuntimeError("private failure detail")

    with client_with_worker(FakeLLM(responder=broken), database_url=database_url) as client:
        created = client.post("/reviews", json={"article": "A failing draft."})
        location = created.headers["Location"]
        async with asyncio.timeout(8):
            while (detail := client.get(location).json())["status"] != "failed":
                await asyncio.sleep(0.02)
        assert detail["last_error"] == "The worker could not complete this review."

    async with await AsyncConnection.connect(database_url) as conn:
        rows = await (
            await conn.execute("SELECT attempts, claimed_by, heartbeat_at FROM reviews")
        ).fetchall()
    assert rows == [(3, None, None)]


async def test_stale_heartbeat_cannot_override_a_live_worker_lock(database_url: str) -> None:
    repository = ReviewRepository(database_url)
    await repository.initialize()
    queued = await repository.create_review("Draft.")
    owner = uuid4()
    async with repository.claim_review(owner, 60) as claimed:
        assert claimed is not None and claimed.id == queued.id
        assert await repository.heartbeat(queued.id, owner)
        assert not await repository.heartbeat(queued.id, uuid4())
        async with repository.claim_review(uuid4(), 0) as competing:
            assert competing is None


async def test_postgres_notifies_workers_when_a_review_is_queued(database_url: str) -> None:
    repository = ReviewRepository(database_url)
    await repository.initialize()
    ready = asyncio.Event()
    listener = asyncio.create_task(repository.listen_for_reviews(ready.set))
    try:
        async with asyncio.timeout(5):
            await ready.wait()
            ready.clear()
            await repository.create_review("New draft.")
            await ready.wait()
    finally:
        listener.cancel()
        await asyncio.gather(listener, return_exceptions=True)


async def test_jobs_api_creates_and_reads_a_prepared_postgres_job(
    database_url: str, tmp_path: Path
) -> None:
    async def respond(call: FakeCall) -> FakeAnswer:
        if call.schema is StyleGuideAnswer:
            raise LLMOutputError("Invalid style result.")
        return await fact_check_steps(call)

    llm = FakeLLM(responder=respond)
    with client_with_worker(llm, database_url=database_url) as client:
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
        [listed] = client.get("/reviews").json()
        assert listed["id"] == created.json()["id"]
        assert listed["preview"] == "Statins cut heart deaths."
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

    output = tmp_path / "overrides.jsonl"
    assert await export_editor_overrides(database_url, output) == 1
    [case] = load_editor_overrides(output)
    assert case.id == f"{created.json()['id']}:1:{claim['claim']['id']}"
    assert case.text == claim["claim"]["text"]
    assert case.text != claim["claim"]["source_sentence"]
    assert case.ai_label == "supported"
    assert case.label == "contradicted"
    assert case.reason == "Audit."


async def test_restart_reuses_revision_saved_before_checkpoint(
    database_url: str, tmp_path: Path
) -> None:
    repository = ReviewRepository(database_url)
    await repository.initialize()
    draft = "  Their draft.  Keep this sentence.\r\n"
    revised = "  The draft is ready.  Keep this sentence.\r\n"
    job = await repository.create_review(draft)
    assert await repository.transition(job.id, expected="queued", status="running")
    config: RunnableConfig = {"configurable": {"thread_id": str(job.id)}}

    class InterruptAfterSave:
        async def group_findings(
            self, review_id: UUID, version: int, findings: Collection[ReviewFinding]
        ) -> frozenset[str]:
            return await repository.group_findings(review_id, version, findings)

        async def set_aside_findings(self, review_id: UUID, version: int) -> frozenset[str]:
            return await repository.set_aside_findings(review_id, version)

        async def save_revision(
            self,
            review_id: UUID,
            previous_version: int,
            text: str,
            kept: Sequence[ReviewFinding],
        ) -> None:
            await repository.save_revision(review_id, previous_version, text, kept)
            raise RuntimeError("Simulated stop after version write")

    async def respond(call: FakeCall) -> FakeAnswer:
        if call.schema is RevisionAnswer:
            return {"replacements": [{"sentence_id": 1, "text": "The draft is ready."}]}
        return await by_agent(call)

    llm = FakeLLM(responder=respond)
    user_decision = SendBackDecision(action="send_back", editor_name="Dana", notes="Clarify.")
    async with open_review_checkpointer(database_url) as saver:
        graph = build_review_graph(
            llm, checkpointer=saver, editorial=True, revision_store=InterruptAfterSave()
        )
        await graph.ainvoke(
            {"article": draft, "original_draft": draft, "review_version": 1},
            config,
            durability="sync",
        )
        assert await repository.transition(job.id, expected="running", status="waiting_for_editor")
        assert await repository.record_decision(job.id, 1, user_decision) is not None
        revising = await repository.get_review(job.id)
        assert revising is not None and revising.status == "revising"
        with pytest.raises(RuntimeError, match="Simulated stop"):
            await graph.ainvoke(
                Command(resume=user_decision.model_dump(mode="json")), config, durability="sync"
            )

    assert len([call for call in llm.calls if call.schema is RevisionAnswer]) == 1
    assert [version.text for version in await repository.list_versions(job.id)] == [draft, revised]
    resumed_llm = FakeLLM(responder=by_agent)
    with client_with_worker(
        resumed_llm, database_url=database_url, corpus_path=tmp_path / "missing"
    ) as client:
        async with asyncio.timeout(5):
            while (detail := client.get(f"/reviews/{job.id}").json())[
                "status"
            ] != "waiting_for_editor":
                assert detail["status"] != "failed"
                await asyncio.sleep(0.02)
        assert detail["current_version"] == 2
        assert client.get("/reviews").json()[0]["preview"] == " ".join(revised.split())
        assert [item["text"] for item in detail["versions"]] == [draft, revised]
        assert detail["decisions"][0]["action"] == "send_back"

    assert len(resumed_llm.calls) == 3
    assert all(call.schema is not RevisionAnswer for call in resumed_llm.calls)
