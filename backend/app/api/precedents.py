"""Show the editor a past override on a similar claim. Verdicts are never changed here."""

import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.api.deps import get_editorial_graph, get_review_repository, get_settings_from_app
from app.core.config import Settings
from app.memory.precedents import Precedent, PrecedentFinder
from app.security.workspaces import NoMemoryOwner, memory_owner
from app.storage.reviews import ReviewRepository
from app.workflows.review_graph import ReviewGraph

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/reviews/{review_id}/claims/{claim_id}", tags=["editor memory"])


def get_precedent_finder(request: Request) -> PrecedentFinder:
    return request.app.state.precedents


@router.get("/precedent")
async def similar_override(
    review_id: UUID,
    claim_id: str,
    settings: Annotated[Settings, Depends(get_settings_from_app)],
    repository: Annotated[ReviewRepository, Depends(get_review_repository)],
    graph: Annotated[ReviewGraph, Depends(get_editorial_graph)],
    finder: Annotated[PrecedentFinder, Depends(get_precedent_finder)],
) -> Precedent | None:
    """The current editor's closest past override from another review, or null."""
    if await repository.get_review(review_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Review not found.")
    try:
        editor = memory_owner(settings.demo_mode)
    except NoMemoryOwner:
        return None
    snapshot = await graph.aget_state({"configurable": {"thread_id": str(review_id)}})
    response = snapshot.values.get("response")
    fact_check = response.fact_check_result if response is not None else None
    results = fact_check.results if fact_check is not None else []
    claim = next((item.claim.text for item in results if item.claim.id == claim_id), None)
    if claim is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Claim not found.")
    try:
        past = await repository.memory.precedents(editor, excluding=review_id)
        return await finder.find(claim, past)
    except Exception:
        # A hint is a convenience. Without it the claim card is complete.
        logger.exception("Could not look for similar overrides in review %s", review_id)
        return None
