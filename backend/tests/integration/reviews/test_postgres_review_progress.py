"""Active saved-review progress from the worker through both HTTP reads."""

import asyncio
from threading import Event
from uuid import uuid4

import pytest
from psycopg import AsyncConnection

from app.agents.claim_extractor import ExtractedClaims
from app.agents.style_guide import StyleGuideAnswer
from app.agents.verifier import VerifierAnswer
from app.models.editor_decision import SendBackDecision
from app.models.progress import ReviewProgress
from app.storage.reviews import ReviewRepository
from tests.support.fact_check import fact_check_steps
from tests.support.fakes import FakeAnswer, FakeCall, FakeLLM, prompt_data
from tests.support.worker_client import client_with_worker

pytestmark = pytest.mark.integration


async def test_live_progress_reports_completed_claims_and_separate_sections(
    database_url: str,
) -> None:
    release = Event()
    first = "Statins cut heart deaths."
    second = "Statins reduce heart deaths."

    async def respond(call: FakeCall) -> FakeAnswer:
        if call.schema is ExtractedClaims:
            return {"claims": [{"text": text, "source_sentence": text} for text in (first, second)]}
        if call.schema is StyleGuideAnswer or (
            call.schema is VerifierAnswer and prompt_data(call.prompt).splitlines()[1] == second
        ):
            while not release.is_set():
                await asyncio.sleep(0.02)
        if call.schema is StyleGuideAnswer:
            return {"score": 100, "issues": [], "summary": "No style issues."}
        return await fact_check_steps(call)

    with client_with_worker(FakeLLM(responder=respond), database_url=database_url) as client:
        created = client.post("/reviews", json={"article": f"{first} {second}"})
        assert created.status_code == 202
        location = created.headers["Location"]
        try:
            async with asyncio.timeout(10):
                while True:
                    detail = client.get(location).json()
                    progress = detail["progress"] or {}
                    if (
                        progress.get("fact_check", {}).get("done") == 1
                        and progress.get("grammar", {}).get("done") == 1
                        and "style" in progress
                    ):
                        break
                    assert detail["status"] not in ("failed", "waiting_for_editor")
                    await asyncio.sleep(0.03)
            assert detail["status"] == "running"
            assert progress["grammar"]["label"] == "Grammar complete"
            assert progress["style"]["done"] == 0
            assert progress["fact_check"] == {
                "stage": "fact_check",
                "label": "Checking claim 2 of 2",
                "done": 1,
                "total": 2,
            }
            [summary] = client.get("/reviews").json()
            assert summary["progress"] == progress
        finally:
            release.set()

        async with asyncio.timeout(10):
            while (detail := client.get(location).json())["status"] != "waiting_for_editor":
                assert detail["status"] != "failed"
                await asyncio.sleep(0.03)
        assert detail["progress"] is None


async def test_progress_write_is_owned_throttled_and_bound_to_version(database_url: str) -> None:
    repository = ReviewRepository(database_url)
    await repository.initialize()
    job = await repository.create_review("Original draft.")
    worker_id = uuid4()
    progress: ReviewProgress = {
        "grammar": {"stage": "grammar", "label": "Checking grammar", "done": 0, "total": 1}
    }
    async with repository.claim_review(worker_id, 60):
        assert await repository.save_progress(job.id, worker_id, 1, progress)
        assert not await repository.save_progress(job.id, worker_id, 1, progress)
        await repository.finish_claim(job.id, worker_id, status="waiting_for_editor")
    await repository.record_decision(
        job.id, 1, SendBackDecision(action="send_back", editor_name="Dana", notes="Clarify.")
    )
    async with repository.claim_review(worker_id, 60):
        async with await AsyncConnection.connect(database_url) as conn:
            await conn.execute(
                "UPDATE reviews SET progress_written_at = now() - interval '2 seconds' "
                "WHERE id = %s",
                (job.id,),
            )
        assert not await repository.save_progress(job.id, uuid4(), 1, progress)
        assert await repository.save_progress(job.id, worker_id, 1, progress)
        await repository.save_revision(job.id, 1, "Revised draft.")
        assert not await repository.save_progress(job.id, worker_id, 1, progress)
        revised = await repository.get_review(job.id)
        assert revised is not None and revised.current_version == 2 and revised.progress is None
