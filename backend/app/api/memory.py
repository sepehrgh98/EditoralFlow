"""Private editor memory settings and aggregate admin counts."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, StrictBool

from app.api.deps import get_review_repository, get_settings_from_app
from app.api.workspace import require_admin
from app.core.config import Settings
from app.security.workspaces import NoMemoryOwner, memory_owner
from app.storage.reviews import ReviewRepository

router = APIRouter(prefix="/memory", tags=["editor memory"])
type Config = Annotated[Settings, Depends(get_settings_from_app)]
type Repository = Annotated[ReviewRepository, Depends(get_review_repository)]


def owner(settings: Config) -> UUID | None:
    try:
        return memory_owner(settings.demo_mode)
    except NoMemoryOwner as exc:
        raise HTTPException(403, "Sign in as an editor to manage memory.") from exc


type Editor = Annotated[UUID | None, Depends(owner)]


@router.get("")
async def overview(editor: Editor, repository: Repository, response: Response) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return await repository.memory.overview(editor)


@router.get("/counts")
async def counts(settings: Config, repository: Repository) -> dict[str, int]:
    require_admin(settings)
    return await repository.memory.counts()


class Pause(BaseModel):
    paused: StrictBool


@router.post("/pause", status_code=204)
async def pause(body: Pause, editor: Editor, repository: Repository) -> None:
    await repository.memory.set_paused(editor, body.paused)


@router.delete("/{kind}/{item_id}", status_code=204)
async def forget(
    kind: Literal["preferences", "saved", "overrides"],
    item_id: int,
    editor: Editor,
    repository: Repository,
) -> None:
    store = repository.memory
    if kind == "preferences":
        removed = await store.forget(item_id, editor)
    else:
        removed = await store.remove(editor, kind, item_id)
    if not removed:
        raise HTTPException(404, "Memory item not found.")


@router.delete("", status_code=204)
async def clear(editor: Editor, repository: Repository) -> None:
    await repository.memory.clear(editor)
