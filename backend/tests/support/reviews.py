from collections.abc import Collection, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from uuid import UUID, uuid4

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
from tests.support.worker import MemoryRepository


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
