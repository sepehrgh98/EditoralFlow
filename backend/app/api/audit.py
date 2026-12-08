"""Local inspection of the activity log pending admin authentication."""

from ipaddress import ip_address
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.api.deps import get_settings_from_app
from app.api.workspace import require_admin
from app.core.config import Settings
from app.security.audit import AuditAction, AuditEvent, AuditRepository

router = APIRouter(prefix="/audit", tags=["audit"])


def loopback(request: Request) -> bool:
    try:
        return bool(request.client and ip_address(request.client.host).is_loopback)
    except ValueError:
        return False


@router.get("")
async def list_events(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings_from_app)],
    action: AuditAction | None = None,
    actor: Annotated[str | None, Query(min_length=1, max_length=80)] = None,
    review_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    before: Annotated[int | None, Query(gt=0)] = None,
) -> list[AuditEvent]:
    repository: AuditRepository | None = request.app.state.audit_repository
    if settings.demo_mode:
        require_admin(settings)
    elif not settings.audit_local_enabled or not loopback(request):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Local audit access is disabled.")
    if repository is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="Audit requires Postgres.")
    return await repository.list_events(
        action=action, review_id=review_id, limit=limit, before=before, actor=actor
    )
