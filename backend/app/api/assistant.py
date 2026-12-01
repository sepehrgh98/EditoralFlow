"""Ask the editor's assistant and reopen the chat for a saved review."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.api.deps import get_review_repository
from app.api.errors import llm_errors_as_http
from app.models.assistant import AssistantExchange, AssistantQuestion
from app.storage.assistant import AssistantRepository
from app.storage.reviews import ReviewRepository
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


async def require_review(
    review_id: UUID, reviews: Annotated[ReviewRepository, Depends(get_review_repository)]
) -> None:
    if await reviews.get_review(review_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Review not found.")


@router.get("", dependencies=[Depends(require_review)])
async def assistant_history(
    review_id: UUID, repository: Annotated[AssistantRepository, Depends(get_assistant_repository)]
) -> list[AssistantExchange]:
    return await repository.list_messages(review_id)


@router.post("", dependencies=[Depends(require_review)])
async def assistant_question(
    review_id: UUID,
    body: AssistantQuestion,
    graph: Annotated[AssistantGraph, Depends(get_assistant_graph)],
    repository: Annotated[AssistantRepository, Depends(get_assistant_repository)],
) -> AssistantExchange:
    history = await repository.list_messages(review_id)
    with llm_errors_as_http("editor assistant"):
        response = await ask_assistant(graph, review_id, body.question, history)
    return await repository.save_message(review_id, body.question, response)
