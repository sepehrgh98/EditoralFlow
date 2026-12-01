"""Read saved editorial jobs and submit new drafts."""

from typing import Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.editor_decision import RecordedDecision
from app.models.review import EditorialReviewResponse, ReviewResponse
from app.services.review_reads import ReviewReader, ReviewReadError, read_review
from app.storage.reviews import ReviewJob, ReviewListItem, ReviewStatus, ReviewVersion
from app.tools.registry import ToolError, ToolInput
from app.workflows.review_graph import ReviewGraph


class ToolReviewRepository(ReviewReader, Protocol):
    async def create_review(self, text: str) -> ReviewJob: ...


class CreateReviewInput(ToolInput):
    article: str = Field(min_length=1, max_length=20_000)

    @field_validator("article")
    @classmethod
    def _not_blank(cls, article: str) -> str:
        if not article.strip():
            raise ValueError("Article must not be blank.")
        return article


class CreateReviewOutput(BaseModel):
    id: UUID


async def create_review(
    request: CreateReviewInput, repository: ToolReviewRepository | None
) -> CreateReviewOutput:
    if repository is None:
        raise ToolError("Saved reviews are unavailable.")
    job = await repository.create_review(request.article)
    return CreateReviewOutput(id=job.id)


class GetReviewInput(ToolInput):
    review_id: UUID


class GetReviewOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    status: ReviewStatus
    current_version: int
    version: ReviewVersion
    versions: list[ReviewVersion]
    results: EditorialReviewResponse | ReviewResponse | None
    decisions: list[RecordedDecision]


class ListReviewsInput(ToolInput):
    pass


class ListReviewsOutput(BaseModel):
    reviews: list[ReviewListItem]


async def get_review(
    request: GetReviewInput, repository: ReviewReader | None, graph: ReviewGraph | None
) -> GetReviewOutput:
    if repository is None or graph is None:
        raise ToolError("Saved reviews are unavailable.")
    try:
        detail = await read_review(request.review_id, repository, graph)
    except ReviewReadError as exc:
        raise ToolError(str(exc)) from exc
    return GetReviewOutput.model_validate(detail)


async def list_reviews(
    _request: ListReviewsInput, repository: ReviewReader | None
) -> ListReviewsOutput:
    if repository is None:
        raise ToolError("Saved reviews are unavailable.")
    return ListReviewsOutput(reviews=await repository.list_reviews())
