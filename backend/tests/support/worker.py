import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.models.editor_decision import RecordedDecision
from app.models.progress import ReviewProgress
from app.storage.reviews import ReviewJob, ReviewStatus, ReviewVersion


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
