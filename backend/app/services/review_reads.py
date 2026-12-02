"""Read saved reviews for the API and shared tools."""

from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

from app.models.editor_decision import RecordedDecision
from app.models.review import EditorialReviewResponse, ReviewResponse
from app.storage.reviews import ReviewJob, ReviewListItem, ReviewVersion
from app.workflows.review_graph import ReviewGraph


class ReviewReader(Protocol):
    async def get_review(self, review_id: UUID) -> ReviewJob | None: ...
    async def list_versions(self, review_id: UUID) -> list[ReviewVersion]: ...
    async def list_decisions(self, review_id: UUID) -> list[RecordedDecision]: ...
    async def list_reviews(self) -> list[ReviewListItem]: ...


class ReviewReadError(Exception):
    """Saved review data is incomplete."""


class ReviewNotFound(ReviewReadError):
    """The requested review does not exist."""


@dataclass(frozen=True)
class ReviewDetails(ReviewJob):
    version: ReviewVersion
    versions: list[ReviewVersion]
    results: EditorialReviewResponse | ReviewResponse | None
    decisions: list[RecordedDecision]


async def read_review(
    review_id: UUID, repository: ReviewReader, graph: ReviewGraph
) -> ReviewDetails:
    job = await repository.get_review(review_id)
    if job is None:
        raise ReviewNotFound("Review not found.")

    versions = await repository.list_versions(review_id)
    version = next((item for item in versions if item.version == job.current_version), None)
    if version is None:
        raise ReviewReadError("Review is missing its current draft.")

    results = None
    if job.status in ("waiting_for_editor", "approved", "rejected"):
        snapshot = await graph.aget_state({"configurable": {"thread_id": str(job.id)}})
        results = snapshot.values.get("response")

    return ReviewDetails(
        id=job.id,
        status=job.status,
        current_version=job.current_version,
        created_at=job.created_at,
        updated_at=job.updated_at,
        version=version,
        versions=versions,
        results=results,
        decisions=await repository.list_decisions(review_id),
    )
