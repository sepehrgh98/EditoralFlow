import asyncio
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.api.reviews import router
from app.models.editor_decision import ApproveDecision, EditorDecision, RecordedDecision
from app.storage.reviews import ReviewJob, ReviewVersion
from app.workflows.review_graph import build_review_graph
from app.workflows.review_worker import ReviewWorker
from tests.fakes import FakeLLM
from tests.test_api import by_agent, client_with
from tests.test_review_worker import MemoryRepository, wait_until


class JobRepository(MemoryRepository):
    def __init__(self) -> None:
        super().__init__(count=0)
        self.versions: dict[UUID, ReviewVersion] = {}

    async def create_review(self, text: str) -> ReviewJob:
        now = datetime.now(UTC)
        job = ReviewJob(uuid4(), "queued", 1, now, now)
        self.jobs[job.id] = job
        self.versions[job.id] = ReviewVersion(job.id, 1, text, "writer", now)
        return job

    async def list_reviews(self) -> list[ReviewJob]:
        return list(reversed(self.jobs.values()))

    async def list_versions(self, review_id: UUID) -> list[ReviewVersion]:
        return [self.versions[review_id]]

    async def record_decision(
        self, review_id: UUID, version: int, decision: EditorDecision
    ) -> RecordedDecision | None:
        job = self.jobs[review_id]
        if job.current_version != version or not await self.transition(
            review_id, expected="waiting_for_editor", status="running"
        ):
            return None
        is_approval = isinstance(decision, ApproveDecision)
        saved = RecordedDecision(
            id=1,
            review_id=review_id,
            version=version,
            action=decision.action,
            editor_name=decision.editor_name,
            notes=None if is_approval else decision.reason,
            overrides=decision.overrides if is_approval else [],
            created_at=datetime.now(UTC),
        )
        self.decisions.setdefault(review_id, []).append(saved)
        return saved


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
        assert summary[0]["created_at"]
        assert summary[0]["updated_at"]

        queued = (await client.get(location)).json()
        assert queued["status"] == "queued"
        assert queued["current_version"] == queued["version"]["version"] == 1
        assert queued["version"]["text"] == "Second draft.\n"
        assert queued["results"] is None
        assert llm.calls == []

        worker = ReviewWorker(repository, graph, concurrency=1)
        async with worker.run(), asyncio.timeout(5):
            while True:
                prepared = (await client.get(location)).json()
                if prepared["status"] == "waiting_for_editor":
                    break
                await asyncio.sleep(0.01)

        assert prepared["results"]["grammar_result"]["score"] == 85
        assert prepared["results"]["style_result"]["score"] == 70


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
        worker = ReviewWorker(repository, graph, concurrency=1)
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
        async with ReviewWorker(repository, restarted, concurrency=1).run():
            await wait_until(lambda: repository.jobs[job.id].status == result_status)

        final = (await client.get(location)).json()
        assert final["status"] == result_status
        assert final["results"]["grammar_result"]["score"] == 85
        assert final["decisions"] == [decision.json()]
        assert (await client.post(endpoint, json=request)).status_code == 409
