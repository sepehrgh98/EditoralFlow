import asyncio
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from langgraph.checkpoint.memory import InMemorySaver

from app.api.reviews import router
from app.storage.reviews import ReviewJob, ReviewVersion
from app.workflows.review_graph import build_review_graph
from app.workflows.review_worker import ReviewWorker
from tests.fakes import FakeLLM
from tests.test_api import by_agent, client_with
from tests.test_review_worker import MemoryRepository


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
