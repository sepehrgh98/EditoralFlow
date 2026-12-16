import asyncio
from collections.abc import Collection, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.agents.revise import RevisionAnswer
from app.api.reviews import router
from app.llm.base import LLMOutputError
from app.memory.findings import ReviewFinding
from app.models.editor_decision import (
    ApproveDecision,
    EditorDecision,
    RecordedDecision,
    RejectDecision,
    SendBackDecision,
)
from app.models.fact_check import ClaimResult
from app.storage.reviews import ReviewJob, ReviewListHead, ReviewListItem, ReviewVersion
from app.workflows.review_graph import build_review_graph
from app.workflows.review_worker import ReviewWorker
from tests.fakes import FakeAnswer, FakeCall, FakeLLM
from tests.test_api import by_agent, client_with
from tests.test_review_worker import MemoryRepository, wait_until


class JobRepository(MemoryRepository):
    def __init__(self) -> None:
        super().__init__(count=0)
        self.versions: dict[UUID, list[ReviewVersion]] = {}

    async def create_review(self, text: str) -> ReviewJob:
        now = datetime.now(UTC)
        job = ReviewJob(uuid4(), "queued", 1, now, now)
        self.jobs[job.id] = job
        self.versions[job.id] = [ReviewVersion(job.id, 1, text, "writer", now)]
        return job

    async def list_reviews(self) -> list[ReviewListItem]:
        return [
            ReviewListItem(
                **asdict(job), preview=self.versions[job.id][job.current_version - 1].text[:160]
            )
            for job in reversed(self.jobs.values())
        ]

    async def list_review_heads(self) -> list[ReviewListHead]:
        return [
            ReviewListHead(
                **asdict(item),
                head=self.versions[item.id][item.current_version - 1].text[:400],
            )
            for item in await self.list_reviews()
        ]

    async def list_versions(self, review_id: UUID) -> list[ReviewVersion]:
        return self.versions[review_id]

    async def record_decision(
        self,
        review_id: UUID,
        version: int,
        decision: EditorDecision,
        claims: Collection[ClaimResult] = (),
    ) -> RecordedDecision | None:
        job = self.jobs[review_id]
        if job.current_version != version or not await self.transition(
            review_id,
            expected="waiting_for_editor",
            status="revising" if isinstance(decision, SendBackDecision) else "running",
        ):
            return None
        notes = None
        if isinstance(decision, RejectDecision):
            notes = decision.reason
        elif isinstance(decision, SendBackDecision):
            notes = decision.notes
        saved = RecordedDecision(
            id=sum(map(len, self.decisions.values())) + 1,
            review_id=review_id,
            version=version,
            action=decision.action,
            editor_name=decision.editor_name,
            notes=notes,
            overrides=decision.overrides if isinstance(decision, ApproveDecision) else [],
            created_at=datetime.now(UTC),
        )
        self.attempts[review_id] = 0
        self.decisions.setdefault(review_id, []).append(saved)
        return saved

    async def group_findings(
        self, review_id: UUID, version: int, findings: Collection[ReviewFinding]
    ) -> frozenset[str]:
        return frozenset()

    async def set_aside_findings(self, review_id: UUID, version: int) -> frozenset[str]:
        return frozenset()

    async def grouped_refs(self) -> dict[UUID, frozenset[str]]:
        return {}

    async def save_revision(
        self,
        review_id: UUID,
        previous_version: int,
        text: str,
        kept: Sequence[ReviewFinding] = (),
    ) -> None:
        job = self.jobs[review_id]
        assert job.status == "revising"
        assert job.current_version == previous_version
        version = previous_version + 1
        self.versions[review_id].append(
            ReviewVersion(review_id, version, text, "ai", datetime.now(UTC))
        )
        self.jobs[review_id] = ReviewJob(
            job.id, "running", version, job.created_at, datetime.now(UTC)
        )


async def test_create_list_and_poll_jobs_with_in_memory_checkpoint() -> None:
    repository = JobRepository()
    llm = FakeLLM(responder=by_agent)
    graph = build_review_graph(llm, checkpointer=InMemorySaver())
    app = FastAPI()
    app.state.review_repository = repository
    app.state.editorial_graph = graph
    app.include_router(router)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/reviews")).json() == []
        assert (await client.post("/reviews", json={"article": "  "})).status_code == 422
        assert (await client.get("/reviews/not-a-uuid")).status_code == 422
        assert (await client.get(f"/reviews/{uuid4()}")).status_code == 404
        first = await client.post("/reviews", json={"article": "First draft."})
        second = await client.post("/reviews", json={"article": "Second draft.\n"})
        assert first.status_code == second.status_code == 202
        review_id = second.json()["id"]
        location = second.headers["Location"]
        assert location == f"/reviews/{review_id}"
        summary = (await client.get("/reviews")).json()
        assert [job["id"] for job in summary] == [review_id, first.json()["id"]]
        assert summary[0]["status"] == "queued"
        assert summary[0]["title"] == "Second draft."
        assert summary[0]["findings"] is None
        assert summary[0]["created_at"]
        assert summary[0]["updated_at"]

        queued = (await client.get(location)).json()
        assert queued["status"] == "queued"
        assert queued["current_version"] == queued["version"]["version"] == 1
        assert queued["version"]["text"] == "Second draft.\n"
        assert queued["results"] is None
        assert llm.calls == []

        worker = ReviewWorker(repository, graph, concurrency=1, poll_interval=0.02)
        async with worker.run(), asyncio.timeout(5):
            while True:
                prepared = (await client.get(location)).json()
                if prepared["status"] == "waiting_for_editor":
                    break
                await asyncio.sleep(0.01)

        assert prepared["results"]["grammar_result"]["score"] == 85
        assert prepared["results"]["style_result"]["score"] == 70

        # The list adds a derived title and, once results exist, finding counts (ADR 0035).
        listed = {job["id"]: job for job in (await client.get("/reviews")).json()}
        assert listed[review_id]["title"] == "Second draft."
        assert listed[review_id]["findings"] == {
            "supported": 0,
            "contradicted": 0,
            "needs_review": 0,
            "style": len(prepared["results"]["style_result"]["issues"]),
            "grammar": len(prepared["results"]["grammar_result"]["issues"]),
        }


def test_job_endpoints_require_database_but_quick_mode_stays_available() -> None:
    with client_with(FakeLLM(responder=by_agent)) as client:
        for response in (
            client.post("/reviews", json={"article": "A draft."}),
            client.get("/reviews"),
            client.get(f"/reviews/{uuid4()}"),
        ):
            assert response.status_code == 503
            assert "DATABASE_URL" in response.json()["detail"]

        quick = client.post("/review", json={"article": "A draft."})
        assert quick.status_code == 200
        assert set(quick.json()) == {"grammar_result", "style_result"}


@pytest.mark.parametrize("action", ["approve", "reject"])
async def test_waiting_job_resumes_one_saved_decision_after_restart(action: str) -> None:
    repository = JobRepository()
    llm = FakeLLM(responder=by_agent)
    saver = InMemorySaver()
    graph = build_review_graph(llm, checkpointer=saver, editorial=True)
    app = FastAPI()
    app.state.review_repository = repository
    app.state.editorial_graph = graph
    app.include_router(router)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        job = await repository.create_review("Draft.")
        location = f"/reviews/{job.id}"
        endpoint = f"{location}/decision"
        request = {"action": action, "editor_name": "Dana"}
        if action == "reject":
            request["reason"] = "Needs a new draft."

        assert (await client.post(endpoint, json=request)).status_code == 409
        worker = ReviewWorker(repository, graph, concurrency=1, poll_interval=0.02)
        async with worker.run():
            await wait_until(lambda: repository.jobs[job.id].status == "waiting_for_editor")
        config: RunnableConfig = {"configurable": {"thread_id": str(job.id)}}
        paused = await graph.aget_state(config)
        assert paused.interrupts
        assert len(llm.calls) == 3
        assert (await client.get(location)).json()["decisions"] == []

        invalid = {
            "action": "approve",
            "editor_name": "Dana",
            "overrides": [
                {"claim_id": "unknown", "label": "contradicted", "reason": "My reason"},
            ],
        }
        assert (await client.post(endpoint, json=invalid)).status_code == 422
        invalid["overrides"][0]["reason"] = " "
        assert (await client.post(endpoint, json=invalid)).status_code == 422

        decision = await client.post(endpoint, json=request)
        assert decision.status_code == 202
        assert decision.json()["editor_name"] == "Dana"
        assert (await client.post(endpoint, json=request)).status_code == 409
        assert repository.jobs[job.id].status == "running"

        result_status = "approved" if action == "approve" else "rejected"
        if action == "reject":
            # Simulate a restart after the graph finished but before its status was projected.
            await graph.ainvoke(Command(resume=request), config, durability="sync")
        restarted = build_review_graph(FakeLLM(), checkpointer=saver, editorial=True)
        async with ReviewWorker(repository, restarted, concurrency=1, poll_interval=0.02).run():
            await wait_until(lambda: repository.jobs[job.id].status == result_status)

        final = (await client.get(location)).json()
        assert final["status"] == result_status
        assert final["results"]["grammar_result"]["score"] == 85
        assert final["decisions"] == [decision.json()]
        assert (await client.post(endpoint, json=request)).status_code == 409


async def test_send_back_preserves_unflagged_text_and_caps_revision_at_version_four() -> None:
    repository = JobRepository()
    drafts = ["  Untouched opening.\r\n\r\nTheir draft.  Untouched ending.\n"]
    revision = 0

    async def respond(call: FakeCall) -> FakeAnswer:
        nonlocal revision
        if call.schema is RevisionAnswer:
            assert "Untouched opening" not in call.prompt
            assert "Untouched ending" not in call.prompt
            assert call.tier == "strong"
            revision += 1
            return {"replacements": [{"sentence_id": 1, "text": f"Their draft {revision}."}]}
        if revision == 1 and "style and editorial quality" in call.prompt:
            raise LLMOutputError("No valid style result for version 2.")
        return await by_agent(call)

    llm = FakeLLM(responder=respond)
    graph = build_review_graph(
        llm, checkpointer=InMemorySaver(), editorial=True, revision_store=repository
    )
    app = FastAPI()
    app.state.review_repository = repository
    app.state.editorial_graph = graph
    app.include_router(router)
    job = await repository.create_review(drafts[0])
    worker = ReviewWorker(repository, graph, concurrency=1, poll_interval=0.01)

    async with (
        AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client,
        worker.run(),
    ):
        location = f"/reviews/{job.id}"
        endpoint = f"{location}/decision"
        opts = {
            "action": "send_back",
            "editor_name": "Dana",
            "notes": "Clarify the flagged sentence.",
        }
        await wait_until(lambda: repository.jobs[job.id].status == "waiting_for_editor")

        for round_number in range(1, 4):
            response = await client.post(endpoint, json=opts)
            assert response.status_code == 202
            assert response.json()["version"] == round_number
            assert response.json()["notes"] == opts["notes"]
            await wait_until(lambda: repository.jobs[job.id].status == "waiting_for_editor")
            drafts.append(drafts[0].replace("Their draft.", f"Their draft {round_number}."))
            detail = (await client.get(location)).json()
            assert detail["current_version"] == round_number + 1
            assert detail["version"]["created_by"] == "ai"
            assert [version["text"] for version in detail["versions"]] == drafts
            assert detail["results"]["grammar_result"]["score"] == 85
            if round_number == 1:
                assert detail["results"]["style_result"] is None
                assert set(detail["results"]["failed_sections"]) == {"style"}
            else:
                assert detail["results"]["style_result"]["score"] == 70
                assert not detail["results"]["failed_sections"]

        capped = await client.post(endpoint, json=opts)
        assert capped.status_code == 409
        assert "Revision limit" in capped.json()["detail"]

    assert revision == 3
    assert len(llm.calls) == 19  # Four reviews and grammar critic passes, plus three revisions.
