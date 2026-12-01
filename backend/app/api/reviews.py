"""Create and read saved editorial review jobs."""

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status

from app.api.deps import get_editorial_graph, get_review_repository
from app.api.schemas import ArticleRequest
from app.models.review import EditorialReviewResponse, ReviewResponse
from app.storage.reviews import ReviewJob, ReviewRepository, ReviewVersion
from app.workflows.review_graph import ReviewGraph

router = APIRouter(prefix="/reviews", tags=["editorial reviews"])


@dataclass(frozen=True)
class ReviewCreated:
    id: UUID


@dataclass(frozen=True)
class ReviewDetails(ReviewJob):
    version: ReviewVersion
    results: EditorialReviewResponse | ReviewResponse | None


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
) -> list[ReviewJob]:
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
    if job.status == "waiting_for_editor":
        snapshot = await graph.aget_state({"configurable": {"thread_id": str(job.id)}})
        results = snapshot.values.get("response")

    return ReviewDetails(
        id=job.id,
        status=job.status,
        current_version=job.current_version,
        created_at=job.created_at,
        updated_at=job.updated_at,
        version=version,
        results=results,
    )
