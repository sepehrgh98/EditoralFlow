"""Manage what EditoralFlow has learned about the current editor."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import get_review_repository, get_settings_from_app
from app.core.config import Settings
from app.security.workspaces import NoMemoryOwner, memory_owner
from app.storage.reviews import ReviewRepository

router = APIRouter(prefix="/memory", tags=["editor memory"])


@router.delete("/preferences/{preference_id}", status_code=status.HTTP_204_NO_CONTENT)
async def forget_preference(
    preference_id: int,
    settings: Annotated[Settings, Depends(get_settings_from_app)],
    repository: Annotated[ReviewRepository, Depends(get_review_repository)],
) -> None:
    """Switch a habit off and start its count from zero."""
    try:
        editor = memory_owner(settings.demo_mode)
    except NoMemoryOwner as exc:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="Sign in as an editor to change your memory."
        ) from exc
    if not await repository.memory.forget(preference_id, editor):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Preference not found.")
