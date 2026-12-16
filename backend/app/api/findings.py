"""Save what the editor does with a style or grammar finding. Claims have no such route."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import get_editorial_graph, get_review_repository, get_settings_from_app
from app.core.config import Settings
from app.memory.findings import ReviewFinding, review_findings
from app.memory.learn import SignalAction
from app.security.workspaces import workspace_scope
from app.storage.memory import DismissReason
from app.storage.reviews import ReviewRepository
from app.workflows.review_graph import ReviewGraph

router = APIRouter(prefix="/reviews/{review_id}/findings", tags=["editor memory"])

type Config = Annotated[Settings, Depends(get_settings_from_app)]
type Repository = Annotated[ReviewRepository, Depends(get_review_repository)]
type Graph = Annotated[ReviewGraph, Depends(get_editorial_graph)]
type Ref = Annotated[str, Path(pattern=r"^(style|grammar):\d{1,4}$")]


class NoMemoryOwner(Exception):
    """Guests and the demo admin have no editor memory."""


def memory_owner(settings: Settings) -> UUID | None:
    """The signed-in editor, or None for the single local user."""
    if not settings.demo_mode:
        return None
    scope = workspace_scope.get()
    if scope is None or scope.admin or scope.editor_id is None:
        raise NoMemoryOwner
    return scope.editor_id


class DismissRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(gt=0)
    reason: DismissReason | None = None


class VersionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(gt=0)


class Dismissals(BaseModel):
    available: bool  # False for guests and the demo admin
    dismissed: list[str]


@router.get("/dismissed")
async def list_dismissed(review_id: UUID, settings: Config, repository: Repository) -> Dismissals:
    """The current editor's dismissed findings in the current draft version."""
    job = await repository.get_review(review_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Review not found.")
    try:
        editor = memory_owner(settings)
    except NoMemoryOwner:
        return Dismissals(available=False, dismissed=[])
    refs = await repository.memory.dismissed_by(review_id, job.current_version, editor)
    return Dismissals(available=True, dismissed=sorted(refs))


@router.post("/{ref}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
async def dismiss_finding(
    review_id: UUID,
    ref: Ref,
    body: DismissRequest,
    settings: Config,
    repository: Repository,
    graph: Graph,
) -> None:
    await _record(
        "dismissed", review_id, ref, body.version, settings, repository, graph, body.reason
    )


@router.delete("/{ref}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
async def undo_dismissal(
    review_id: UUID,
    ref: Ref,
    version: Annotated[int, Query(gt=0)],
    settings: Config,
    repository: Repository,
    graph: Graph,
) -> None:
    await _record("undone", review_id, ref, version, settings, repository, graph)


@router.post("/{ref}/keep", status_code=status.HTTP_204_NO_CONTENT)
async def keep_finding(
    review_id: UUID,
    ref: Ref,
    body: VersionRequest,
    settings: Config,
    repository: Repository,
    graph: Graph,
) -> None:
    """The editor added this finding to the send-back notes."""
    await _record("kept", review_id, ref, body.version, settings, repository, graph)


@router.post("/{ref}/restore", status_code=status.HTTP_204_NO_CONTENT)
async def restore_finding(
    review_id: UUID,
    ref: Ref,
    body: VersionRequest,
    settings: Config,
    repository: Repository,
    graph: Graph,
) -> None:
    """The editor wants a grouped finding back, which counts against the habit."""
    await _record("restored", review_id, ref, body.version, settings, repository, graph)


async def _record(
    action: SignalAction,
    review_id: UUID,
    ref: str,
    version: int,
    settings: Settings,
    repository: ReviewRepository,
    graph: ReviewGraph,
    reason: DismissReason | None = None,
) -> None:
    try:
        editor = memory_owner(settings)
    except NoMemoryOwner as exc:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, detail="Sign in as an editor to dismiss findings."
        ) from exc
    finding = await _saved_finding(review_id, ref, version, repository, graph)
    saved = await repository.memory.record(
        action, finding, review_id=review_id, version=version, editor=editor, reason=reason
    )
    if not saved:
        raise _not_waiting()


async def _saved_finding(
    review_id: UUID, ref: str, version: int, repository: ReviewRepository, graph: ReviewGraph
) -> ReviewFinding:
    """Read the finding from the saved results, so the browser never supplies its text."""
    job = await repository.get_review(review_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Review not found.")
    if job.status != "waiting_for_editor" or job.current_version != version:
        raise _not_waiting()
    snapshot = await graph.aget_state({"configurable": {"thread_id": str(review_id)}})
    results = snapshot.values.get("response")
    versions = await repository.list_versions(review_id)
    draft = next((item.text for item in versions if item.version == version), None)
    finding = (
        review_findings(draft, results).get(ref)
        if draft is not None and results is not None
        else None
    )
    if finding is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Finding not found.")
    return finding


def _not_waiting() -> HTTPException:
    return HTTPException(
        status.HTTP_409_CONFLICT,
        detail="This draft version is not waiting for an editor.",
    )
