"""Workspace bootstrap and admin sessions for demo mode."""

import asyncio
import hmac
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg import Error
from pydantic import BaseModel, Field
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import JSONResponse

from app.api.deps import get_settings_from_app
from app.core.config import Settings
from app.security.audit import attribution
from app.security.limits import DemoLimits, LimitHit
from app.security.workspaces import WorkspaceScope, guest, valid_password, workspace_scope
from app.storage.editor_accounts import EditorAccounts
from app.storage.workspaces import ADMIN_TTL_SECONDS, WorkspaceRepository

router = APIRouter(prefix="/workspace", tags=["workspace"])
WORKSPACE_COOKIE = "editoralflow_workspace"
ADMIN_COOKIE = "editoralflow_admin"
EDITOR_COOKIE = "editoralflow_editor"
logger = logging.getLogger(__name__)


class Password(BaseModel):
    password: str = Field(min_length=1, max_length=1024)


def set_cookie(response: Response, name: str, token: str, max_age: int, settings: Settings) -> None:
    response.set_cookie(
        name,
        token,
        max_age=max_age,
        secure=settings.demo_secure_cookies,
        httponly=True,
        samesite="lax",
    )


async def demo_request(request: Request, call_next: RequestResponseEndpoint) -> Response:
    if request.method == "OPTIONS":
        return await call_next(request)
    settings: Settings = request.app.state.settings
    repository: WorkspaceRepository = request.app.state.workspaces
    path = request.url.path
    mcp = path == "/mcp" or path.startswith("/mcp/")
    expected = settings.mcp_token.get_secret_value() if settings.mcp_token else ""
    if request.method not in {"GET", "HEAD"}:
        origin = request.headers.get("origin")
        if (
            origin
            and origin not in settings.cors_origins
            and origin != str(request.base_url).rstrip("/")
        ):
            return JSONResponse({"detail": "Request origin is not allowed."}, status_code=403)
    is_write = request.method in {"POST", "PUT", "PATCH", "DELETE"}
    limits: DemoLimits = request.app.state.demo_limits
    peer = request.client.host if request.client else "unknown"
    if mcp and is_write:
        try:
            await limits.write(peer, login=False)
        except LimitHit as hit:
            return await limit_response(request, hit)
    if mcp:
        scheme, _, supplied = request.headers.get("authorization", "").partition(" ")
        if (
            not expected
            or scheme.lower() != "bearer"
            or not hmac.compare_digest(expected.encode(), supplied.encode())
        ):
            return JSONResponse(
                {"detail": "A valid MCP bearer token is required."},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
    admin = not mcp and await repository.is_admin(request.cookies.get(ADMIN_COOKIE))
    editor = None
    if not (mcp or admin) and (token := request.cookies.get(EDITOR_COOKIE)):
        assert settings.database_url is not None
        editor = await EditorAccounts(settings.database_url.get_secret_value()).session(token)
    if mcp:
        workspace_id = await repository.mcp_workspace(expected)
    elif editor:
        workspace_id = await repository.editor_workspace(editor[0])
    else:
        workspace_id = await repository.active_workspace(request.cookies.get(WORKSPACE_COOKIE))
    new_token = None
    if workspace_id is None and request.method == "GET" and path in {"/workspace", "/reviews"}:
        try:
            await limits.write(peer, login=False)
        except LimitHit as hit:
            return await limit_response(request, hit)
        workspace_id, new_token = await repository.create(request.app.state.editorial_graph)
    scope = workspace_scope.set(
        WorkspaceScope(
            workspace_id, admin, editor[0] if editor else None, editor[1] if editor else None
        )
    )
    current = attribution.get()
    actor = (
        "admin"
        if admin
        else f"editor:{editor[0]}"
        if editor
        else str(workspace_id)
        if workspace_id
        else "visitor"
    )
    audit = attribution.set(type(current)(actor=actor, ip_hash=current.ip_hash))
    try:
        if is_write and not mcp:
            try:
                await limits.write(
                    peer,
                    login=request.method == "POST"
                    and path
                    in {
                        "/workspace/admin",
                        "/editor/login",
                        "/editor/password/reset",
                        "/editor/password",
                    },
                )
            except LimitHit as hit:
                return await limit_response(request, hit)
        if (
            workspace_id is None
            and not admin
            and (path == "/reviews" or path.startswith("/reviews/"))
        ):
            return JSONResponse({"detail": "Review not found."}, status_code=404)
        response = await call_next(request)
        if new_token:
            set_cookie(response, WORKSPACE_COOKIE, new_token, repository.ttl_seconds, settings)
        return response
    finally:
        attribution.reset(audit)
        workspace_scope.reset(scope)


async def limit_response(request: Request, hit: LimitHit) -> JSONResponse:
    limits: DemoLimits = request.app.state.demo_limits
    await limits.record_hit(hit)
    headers = {"Retry-After": str(hit.retry_after)} if hit.retry_after is not None else None
    return JSONResponse(
        {"detail": hit.message},
        status_code=422 if hit.reason == "draft_size" else 429,
        headers=headers,
    )


def get_demo_limits(request: Request) -> DemoLimits | None:
    return getattr(request.app.state, "demo_limits", None)


DemoLimitDependency = Annotated[DemoLimits | None, Depends(get_demo_limits)]


def require_admin(settings: Settings) -> None:
    scope = workspace_scope.get()
    if settings.demo_mode and (scope is None or not scope.admin):
        raise HTTPException(403, "Admin login required.")


def require_editor() -> None:
    if guest():
        raise HTTPException(403, "Sign in as an editor to use this feature.")


@router.get("")
async def session(
    settings: Annotated[Settings, Depends(get_settings_from_app)],
) -> dict[str, bool | str | None]:
    scope = workspace_scope.get()
    return {
        "demo": settings.demo_mode,
        "admin": bool(scope and scope.admin),
        "editorEmail": scope.editor_email if scope else None,
    }


@router.post("/admin")
async def login(
    body: Password,
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_settings_from_app)],
) -> dict[str, bool]:
    if not settings.demo_mode or not settings.admin_password_hash:
        raise HTTPException(404, "Admin login is unavailable.")
    encoded = settings.admin_password_hash.get_secret_value()
    if not await asyncio.to_thread(valid_password, body.password, encoded):
        raise HTTPException(401, "Incorrect password.")
    repository: WorkspaceRepository = request.app.state.workspaces
    token = await repository.admin_login()
    assert settings.database_url is not None
    await EditorAccounts(settings.database_url.get_secret_value()).logout(
        request.cookies.get(EDITOR_COOKIE)
    )
    response.delete_cookie(EDITOR_COOKIE, secure=settings.demo_secure_cookies, httponly=True)
    set_cookie(response, ADMIN_COOKIE, token, ADMIN_TTL_SECONDS, settings)
    return {"admin": True}


@router.delete("/admin")
async def logout(
    request: Request,
    response: Response,
    settings: Annotated[Settings, Depends(get_settings_from_app)],
) -> dict[str, bool]:
    if settings.demo_mode:
        repository: WorkspaceRepository = request.app.state.workspaces
        await repository.admin_logout(request.cookies.get(ADMIN_COOKIE))
    response.delete_cookie(ADMIN_COOKIE, secure=settings.demo_secure_cookies, httponly=True)
    return {"admin": False}


@asynccontextmanager
async def cleanup_workspaces(repository: WorkspaceRepository) -> AsyncIterator[None]:
    async def run() -> None:
        while True:
            try:
                await repository.expire()
            except Error:
                logger.exception("Workspace expiry failed")
            await asyncio.sleep(300)

    task = asyncio.create_task(run())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
