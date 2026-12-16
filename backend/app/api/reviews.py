"""Create and read saved editorial review jobs."""

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Response, status
from pydantic import BeforeValidator

from app.api.deps import get_editorial_graph, get_review_repository
from app.api.schemas import ArticleRequest
from app.api.workspace import DemoLimitDependency, require_editor
from app.models.editor_decision import (
    MAX_REVISION_ROUNDS,
    ApproveDecision,
    EditorDecision,
    RecordedDecision,
    SendBackDecision,
)
from app.models.fact_check import ClaimResult
from app.security.workspaces import guest, workspace_id, workspace_scope
from app.services.review_reads import (
    ReviewDetails,
    ReviewNotFound,
    ReviewReadError,
    ReviewSummary,
    list_review_summaries,
    read_review,
)
from app.storage.reviews import ReviewRepository
from app.workflows.review_graph import ReviewGraph
from app.workflows.review_revisions import revision_targets

router = APIRouter(prefix="/reviews", tags=["editorial reviews"])


@dataclass(frozen=True)
class ReviewCreated:
    id: UUID


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def create_review_job(
    body: ArticleRequest,
    response: Response,
    repository: Annotated[ReviewRepository, Depends(get_review_repository)],
    limits: DemoLimitDependency,
) -> ReviewCreated:
    require_editor()
    if limits is not None:
        await limits.review(workspace_id(), body.article)
    job = await repository.create_review(body.article)
    response.headers["Location"] = f"/reviews/{job.id}"
    return ReviewCreated(id=job.id)


@router.get("")
async def list_review_jobs(
    repository: Annotated[ReviewRepository, Depends(get_review_repository)],
    graph: Annotated[ReviewGraph, Depends(get_editorial_graph)],
) -> list[ReviewSummary]:
    """Saved reviews, newest first, each with a derived title and finding counts (ADR 0035)."""
    return await list_review_summaries(repository, graph)


@router.get("/{review_id}")
async def get_review_job(
    review_id: UUID,
    repository: Annotated[ReviewRepository, Depends(get_review_repository)],
    graph: Annotated[ReviewGraph, Depends(get_editorial_graph)],
) -> ReviewDetails:
    try:
        return await read_review(review_id, repository, graph)
    except ReviewNotFound as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ReviewReadError as exc:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc


def decision_identity(body: object) -> object:
    scope = workspace_scope.get()
    if scope and scope.editor_email and isinstance(body, dict):
        return {**body, "editor_name": scope.editor_email}
    return body


@router.post("/{review_id}/decision", status_code=status.HTTP_202_ACCEPTED)
async def submit_editor_decision(
    review_id: UUID,
    body: Annotated[EditorDecision, BeforeValidator(decision_identity), Body()],
    repository: Annotated[ReviewRepository, Depends(get_review_repository)],
    graph: Annotated[ReviewGraph, Depends(get_editorial_graph)],
    limits: DemoLimitDependency,
) -> RecordedDecision:
    job = await repository.get_review(review_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Review not found.")
    if guest() and (not job.is_sample or isinstance(body, SendBackDecision)):
        require_editor()
    if job.status != "waiting_for_editor":
        raise _not_waiting()

    claims: list[ClaimResult] = []
    if isinstance(body, ApproveDecision) and body.overrides:
        snapshot = await graph.aget_state({"configurable": {"thread_id": str(job.id)}})
        response = snapshot.values.get("response")
        fact_check = response.fact_check_result if response is not None else None
        claims = fact_check.results if fact_check is not None else []
        unknown = sorted(
            {item.claim_id for item in body.overrides} - {item.claim.id for item in claims}
        )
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
        set_aside = await repository.set_aside_findings(review_id, job.current_version)
        if (
            draft is None
            or response is None
            or not revision_targets(draft.text, response, set_aside)
        ):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="The review has no flagged sentences left to revise.",
            )

    if limits is not None and isinstance(body, SendBackDecision):
        await limits.budget()
    decision = await repository.record_decision(review_id, job.current_version, body, claims)
    if decision is None:
        raise _not_waiting()
    return decision


def _not_waiting() -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, detail="Review is not waiting for an editor.")
