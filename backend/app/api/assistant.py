"""Ask the editor's assistant and reopen the chat for a saved review."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.api.connectors import owner as connector_owner
from app.api.deps import get_review_repository, get_settings_from_app
from app.api.errors import llm_errors_as_http
from app.api.workspace import DemoLimitDependency, require_editor
from app.connectors.proposals import ConnectorProposals, ProposalUnavailable
from app.connectors.reads import ConnectorAccess, ConnectorReads
from app.core.config import Settings
from app.llm.context import call_context
from app.memory.context import MemorySource
from app.models.assistant import AssistantExchange, AssistantQuestion, PreferenceCard
from app.models.connector_actions import ProposalApproval, ProposalCard, ProposalEdit
from app.security.workspaces import NoMemoryOwner, memory_owner, workspace_id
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
    if reads is None:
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


async def get_memory(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings_from_app)],
    reviews: Annotated[ReviewRepository, Depends(get_review_repository)],
) -> MemorySource | None:
    try:
        editor = memory_owner(settings.demo_mode)
    except NoMemoryOwner:
        return None
    store = getattr(reviews, "memory", None)
    return (
        MemorySource(editor, store, getattr(request.app.state, "precedents", None))
        if store and not await store.paused(editor)
        else None
    )


type ChatMemory = Annotated[MemorySource | None, Depends(get_memory)]


@router.post("/preferences/{message_id}/{action}", dependencies=[Depends(require_review)])
async def change_preference(
    review_id: UUID,
    message_id: int,
    action: Literal["remember", "dismiss", "undo"],
    memory: ChatMemory,
    repository: Annotated[AssistantRepository, Depends(get_assistant_repository)],
) -> PreferenceCard | None:
    if not memory:
        raise HTTPException(403, "Editor memory is unavailable.")
    if not (card := await repository.change_card(review_id, message_id, memory.editor, action)):
        raise HTTPException(404, "Preference card unavailable.")
    return card if action == "remember" else None


@router.get("", dependencies=[Depends(require_review)])
async def assistant_history(
    review_id: UUID,
    request: Request,
    response: Response,
    memory: ChatMemory,
    repository: Annotated[AssistantRepository, Depends(get_assistant_repository)],
    settings: Annotated[Settings, Depends(get_settings_from_app)],
) -> list[AssistantExchange]:
    response.headers["Cache-Control"] = "no-store"
    history = await repository.list_messages(review_id)
    if memory and history:
        await repository.load_cards(review_id, memory.editor, history)
    proposals: ConnectorProposals | None = getattr(request.app.state, "connector_proposals", None)
    if not history or proposals is None:
        return history
    try:
        owner = connector_owner(request, settings)
    except HTTPException:
        return history
    cards = await proposals.history(owner, review_id)
    for message in history:
        message.proposals = cards.get(message.id, [])
    return history


@router.post("")
async def assistant_question(
    review_id: UUID,
    body: AssistantQuestion,
    reply: Response,
    memory: ChatMemory,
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
            graph,
            review_id,
            body.question,
            history,
            memory=memory,
            connector_access=connector_access,
        )
    reply.headers["Cache-Control"] = "no-store"
    if memory and response.suggestion:
        return await repository.save_message(
            review_id, body.question, response, version=review.current_version, editor=memory.editor
        )
    return await repository.save_message(
        review_id, body.question, response, version=review.current_version
    )


def get_proposals(request: Request) -> ConnectorProposals:
    service: ConnectorProposals | None = getattr(request.app.state, "connector_proposals", None)
    if service is None:
        raise HTTPException(503, "Connector actions are unavailable.")
    return service


Proposals = Annotated[ConnectorProposals, Depends(get_proposals)]
Config = Annotated[Settings, Depends(get_settings_from_app)]


@router.patch("/proposals/{proposal_id}", dependencies=[Depends(require_review)])
async def edit_proposal(
    review_id: UUID,
    proposal_id: UUID,
    body: ProposalEdit,
    request: Request,
    response: Response,
    proposals: Proposals,
    settings: Config,
) -> ProposalCard:
    owner = connector_owner(request, settings)
    response.headers["Cache-Control"] = "no-store"
    try:
        return await proposals.edit(owner, review_id, proposal_id, body.token, body.arguments_json)
    except ProposalUnavailable:
        raise HTTPException(409, "This proposal is no longer current.") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


@router.post("/proposals/{proposal_id}/dismiss", dependencies=[Depends(require_review)])
async def dismiss_proposal(
    review_id: UUID,
    proposal_id: UUID,
    body: ProposalApproval,
    request: Request,
    response: Response,
    proposals: Proposals,
    settings: Config,
) -> ProposalCard:
    owner = connector_owner(request, settings)
    response.headers["Cache-Control"] = "no-store"
    try:
        return await proposals.dismiss(owner, review_id, proposal_id, body.token)
    except ProposalUnavailable:
        raise HTTPException(409, "This proposal is no longer current.") from None


@router.post("/proposals/{proposal_id}/run", dependencies=[Depends(require_review)])
async def run_proposal(
    review_id: UUID,
    proposal_id: UUID,
    body: ProposalApproval,
    request: Request,
    response: Response,
    proposals: Proposals,
    settings: Config,
) -> ProposalCard:
    owner = connector_owner(request, settings)
    response.headers["Cache-Control"] = "no-store"
    try:
        return await proposals.run(owner, review_id, proposal_id, body.token)
    except ProposalUnavailable:
        raise HTTPException(409, "This proposal is no longer current.") from None
