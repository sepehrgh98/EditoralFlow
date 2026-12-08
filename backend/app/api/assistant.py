"""Ask the editor's assistant and reopen the chat for a saved review."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.api.connectors import owner as connector_owner
from app.api.deps import get_review_repository, get_settings_from_app
from app.api.errors import llm_errors_as_http
from app.api.workspace import DemoLimitDependency, require_editor
from app.connectors.reads import ConnectorAccess, ConnectorReads
from app.core.config import Settings
from app.llm.context import call_context
from app.models.assistant import AssistantExchange, AssistantQuestion
from app.security.workspaces import workspace_id
from app.storage.assistant import AssistantRepository
from app.storage.reviews import ReviewJob, ReviewRepository
from app.workflows.assistant_graph import AssistantGraph, ask_assistant

router = APIRouter(prefix="/reviews/{review_id}/assistant", tags=["editor assistant"])


def get_assistant_repository(request: Request) -> AssistantRepository:
    repository: AssistantRepository | None = request.app.state.assistant_repository
    if repository is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="Assistant is unavailable.")
    return repository


def get_assistant_graph(request: Request) -> AssistantGraph:
    graph: AssistantGraph | None = request.app.state.assistant_graph
    if graph is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="Assistant is unavailable.")
    return graph


async def get_connector_access(
    request: Request, settings: Annotated[Settings, Depends(get_settings_from_app)]
) -> ConnectorAccess | None:
    reads: ConnectorReads | None = getattr(request.app.state, "connector_reads", None)
    if reads is None or settings.demo_mode:
        return None
    try:
        owner = connector_owner(request, settings)
    except HTTPException:
        # The saved-review assistant remains available through its existing local entry points.
        return None
    return await reads.access(owner)


async def require_review(
    review_id: UUID, reviews: Annotated[ReviewRepository, Depends(get_review_repository)]
) -> ReviewJob:
    review = await reviews.get_review(review_id)
    if review is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Review not found.")
    return review


@router.get("", dependencies=[Depends(require_review)])
async def assistant_history(
    review_id: UUID, repository: Annotated[AssistantRepository, Depends(get_assistant_repository)]
) -> list[AssistantExchange]:
    return await repository.list_messages(review_id)


@router.post("")
async def assistant_question(
    review_id: UUID,
    body: AssistantQuestion,
    review: Annotated[ReviewJob, Depends(require_review)],
    graph: Annotated[AssistantGraph, Depends(get_assistant_graph)],
    repository: Annotated[AssistantRepository, Depends(get_assistant_repository)],
    limits: DemoLimitDependency,
    connector_access: Annotated[ConnectorAccess | None, Depends(get_connector_access)],
) -> AssistantExchange:
    require_editor()
    if limits is not None:
        await limits.assistant(workspace_id(), review_id)
    history = await repository.list_messages(review_id)
    with (
        llm_errors_as_http("editor assistant"),
        call_context(source="assistant", review_id=review_id, version=review.current_version),
    ):
        response = await ask_assistant(
            graph, review_id, body.question, history, connector_access=connector_access
        )
    return await repository.save_message(
        review_id, body.question, response, version=review.current_version
    )
