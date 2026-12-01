"""Create and read saved editorial review jobs."""

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Response, status

from app.api.deps import get_editorial_graph, get_review_repository
from app.api.schemas import ArticleRequest
from app.models.editor_decision import (
    MAX_REVISION_ROUNDS,
    ApproveDecision,
    EditorDecision,
    RecordedDecision,
    SendBackDecision,
)
from app.models.review import EditorialReviewResponse, ReviewResponse
from app.storage.reviews import ReviewJob, ReviewListItem, ReviewRepository, ReviewVersion
from app.workflows.review_graph import ReviewGraph
from app.workflows.review_revisions import revision_targets

router = APIRouter(prefix="/reviews", tags=["editorial reviews"])


@dataclass(frozen=True)
class ReviewCreated:
    id: UUID


@dataclass(frozen=True)
class ReviewDetails(ReviewJob):
    version: ReviewVersion
    versions: list[ReviewVersion]
    results: EditorialReviewResponse | ReviewResponse | None
    decisions: list[RecordedDecision]


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def create_review_job(
    body: ArticleRequest,
    response: Response,
    repository: Annotated[ReviewRepository, Depends(get_review_repository)],
) -> ReviewCreated:
    job = await repository.create_review(body.article)
    response.headers["Location"] = f"/reviews/{job.id}"
    return ReviewCreated(id=job.id)


@router.get("")
async def list_review_jobs(
    repository: Annotated[ReviewRepository, Depends(get_review_repository)],
) -> list[ReviewListItem]:
    return await repository.list_reviews()


@router.get("/{review_id}")
async def get_review_job(
    review_id: UUID,
    repository: Annotated[ReviewRepository, Depends(get_review_repository)],
    graph: Annotated[ReviewGraph, Depends(get_editorial_graph)],
) -> ReviewDetails:
    job = await repository.get_review(review_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Review not found.")

    versions = await repository.list_versions(review_id)
    version = next((item for item in versions if item.version == job.current_version), None)
    if version is None:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Review is missing its current draft."
        )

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


@router.post("/{review_id}/decision", status_code=status.HTTP_202_ACCEPTED)
async def submit_editor_decision(
    review_id: UUID,
    body: Annotated[EditorDecision, Body()],
    repository: Annotated[ReviewRepository, Depends(get_review_repository)],
    graph: Annotated[ReviewGraph, Depends(get_editorial_graph)],
) -> RecordedDecision:
    job = await repository.get_review(review_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Review not found.")
    if job.status != "waiting_for_editor":
        raise _not_waiting()

    if isinstance(body, ApproveDecision) and body.overrides:
        snapshot = await graph.aget_state({"configurable": {"thread_id": str(job.id)}})
        response = snapshot.values.get("response")
        fact_check = response.fact_check_result if response is not None else None
        claim_ids = (
            {item.claim.id for item in fact_check.results} if fact_check is not None else set()
        )
        unknown = sorted({item.claim_id for item in body.overrides} - claim_ids)
        if unknown:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail={"unknown_claim_ids": unknown},
            )

    if isinstance(body, SendBackDecision):
        if job.current_version > MAX_REVISION_ROUNDS:
            raise HTTPException(status.HTTP_409_CONFLICT, detail="Revision limit reached.")
        snapshot = await graph.aget_state({"configurable": {"thread_id": str(job.id)}})
        response = snapshot.values.get("response")
        versions = await repository.list_versions(review_id)
        draft = next((item for item in versions if item.version == job.current_version), None)
        if draft is None or response is None or not revision_targets(draft.text, response):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="The review has no flagged sentences that can be revised.",
            )

    decision = await repository.record_decision(review_id, job.current_version, body)
    if decision is None:
        raise _not_waiting()
    return decision


def _not_waiting() -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, detail="Review is not waiting for an editor.")
