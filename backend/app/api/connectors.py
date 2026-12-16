"""Start and complete connector OAuth for the current owner."""

from ipaddress import ip_address
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from app.api.deps import get_settings_from_app
from app.connectors.client import ConnectorPermissionError, validate_oauth_url
from app.connectors.imports import ImportPreview, ImportReadRequest, document_body, import_preview
from app.connectors.oauth import ConnectorOAuth, ConnectorOAuthError
from app.connectors.store import Connection
from app.connectors.tools import ConnectorTool, ConnectorTools
from app.core.config import Settings
from app.models.connector_actions import canonical_arguments
from app.security.limits import LimitHit
from app.security.workspaces import workspace_scope

router = APIRouter(prefix="/connectors", tags=["connectors"])
Config = Annotated[Settings, Depends(get_settings_from_app)]
_PRIVATE_HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


class AddConnection(BaseModel):
    endpoint: str = Field(max_length=2048)


def owner(request: Request, settings: Settings) -> UUID | None:
    if settings.demo_mode:
        scope = workspace_scope.get()
        if scope is None or scope.admin or scope.editor_id is None:
            raise HTTPException(403, "Sign in as an editor to manage connected apps.")
        return scope.editor_id
    try:
        local = request.client is not None and ip_address(request.client.host).is_loopback
    except ValueError:
        local = False
    origin = request.headers.get("origin")
    if not local or (
        origin
        and origin not in settings.cors_origins
        and origin != str(request.base_url).rstrip("/")
    ):
        raise HTTPException(403, "Local connector management requires a trusted loopback request.")
    return None


def oauth_service(request: Request) -> ConnectorOAuth:
    service: ConnectorOAuth | None = request.app.state.connector_oauth
    if service is None:
        raise HTTPException(503, "Connector OAuth is not configured.")
    return service


@router.get("")
async def list_connections(
    request: Request, response: Response, settings: Config
) -> list[Connection]:
    editor_id = owner(request, settings)
    response.headers.update(_PRIVATE_HEADERS)
    return await oauth_service(request).store.list(editor_id)


@router.post("", status_code=201)
async def start(
    body: AddConnection, request: Request, response: Response, settings: Config
) -> dict[str, str]:
    editor_id = owner(request, settings)
    try:
        validate_oauth_url(body.endpoint)
    except ValueError:
        raise HTTPException(422, "Enter a valid MCP HTTP endpoint.") from None
    try:
        connection_id, url = await oauth_service(request).start(editor_id, body.endpoint)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except ConnectorOAuthError:
        raise HTTPException(502, "The MCP server could not start OAuth sign-in.") from None
    response.headers.update(_PRIVATE_HEADERS)
    return {"id": str(connection_id), "authorization_url": url}


@router.get("/oauth/callback")
async def callback(request: Request, settings: Config) -> PlainTextResponse:
    editor_id = owner(request, settings)
    state = request.query_params.get("state", "")
    code = request.query_params.get("code", "")
    denied = bool(request.query_params.get("error"))
    if (
        len(state) == 43
        and (denied or 0 < len(code) <= 2048)
        and await oauth_service(request).callback(editor_id, state, code if not denied else "")
    ):
        return PlainTextResponse("Connected. You can close this window.", headers=_PRIVATE_HEADERS)
    return PlainTextResponse(
        "Connector sign-in failed or expired.", status_code=400, headers=_PRIVATE_HEADERS
    )


@router.delete("/{connection_id}", status_code=204)
async def disconnect(connection_id: UUID, request: Request, settings: Config) -> Response:
    editor_id = owner(request, settings)
    if not await oauth_service(request).disconnect(editor_id, connection_id):
        raise HTTPException(404, "Connection not found.")
    return Response(status_code=204)


class ToolReview(BaseModel):
    remote_name: str = Field(min_length=1, max_length=128)
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    read_only_hint: bool
    confirm_read_only: bool
    enabled: bool


class ToolDetails(BaseModel):
    name: str
    remote_name: str
    origin: UUID
    description: str
    input_schema: dict[str, object]
    fingerprint: str
    read_only_hint: bool
    access: Literal["read", "write"]
    enabled: bool
    needs_review: bool
    instruction_warning: bool

    @classmethod
    def from_tool(cls, tool: ConnectorTool) -> "ToolDetails":
        return cls(
            name=tool.name,
            remote_name=tool.remote_name,
            origin=tool.origin,
            description=tool.description,
            input_schema=tool.input_schema,
            fingerprint=tool.fingerprint,
            read_only_hint=tool.read_only_hint,
            access=tool.access,
            enabled=tool.enabled,
            needs_review=tool.needs_review,
            instruction_warning=tool.instruction_warning,
        )


def tool_service(request: Request) -> ConnectorTools:
    service: ConnectorTools | None = request.app.state.connector_tools
    if service is None:
        raise HTTPException(503, "Connectors are not configured.")
    return service


@router.get("/{connection_id}/tools")
async def list_tools(
    connection_id: UUID, request: Request, response: Response, settings: Config
) -> list[ToolDetails]:
    editor_id = owner(request, settings)
    response.headers.update(_PRIVATE_HEADERS)
    tools = await tool_service(request).list_tools(editor_id, connection_id)
    return [ToolDetails.from_tool(tool) for tool in tools]


@router.post("/{connection_id}/tools/refresh")
async def refresh_tools(
    connection_id: UUID, request: Request, response: Response, settings: Config
) -> list[ToolDetails]:
    editor_id = owner(request, settings)
    service = tool_service(request)
    if limits := getattr(request.app.state, "demo_limits", None):
        await limits.budget()
    try:
        tools = await service.refresh(editor_id, connection_id)
    except LimitHit:
        raise
    except Exception:
        # MCP errors may include complete outside response bodies.
        raise HTTPException(502, "Connector tools could not be discovered.") from None
    response.headers.update(_PRIVATE_HEADERS)
    return [ToolDetails.from_tool(tool) for tool in tools]


@router.patch("/{connection_id}/tools")
async def update_tool(
    connection_id: UUID,
    body: ToolReview,
    request: Request,
    response: Response,
    settings: Config,
) -> ToolDetails:
    editor_id = owner(request, settings)
    try:
        tool = await tool_service(request).review(
            editor_id,
            connection_id,
            body.remote_name,
            fingerprint=body.fingerprint,
            read_only_hint=body.read_only_hint,
            confirm_read_only=body.confirm_read_only,
            enabled=body.enabled,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    if tool is None:
        raise HTTPException(409, "This tool is unavailable or has changed. Refresh the tool list.")
    response.headers.update(_PRIVATE_HEADERS)
    return ToolDetails.from_tool(tool)


@router.post("/{connection_id}/import-preview")
async def read_import_preview(
    connection_id: UUID,
    body: ImportReadRequest,
    request: Request,
    response: Response,
    settings: Config,
) -> ImportPreview:
    editor_id = owner(request, settings)
    service = tool_service(request)
    try:
        canonical_arguments(body.arguments)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    tools = await service.list_tools(editor_id, connection_id)
    selected = next(
        (
            tool
            for tool in tools
            if tool.remote_name == body.remote_name
            and tool.fingerprint == body.fingerprint
            and tool.allows_read
        ),
        None,
    )
    if selected is None:
        raise HTTPException(
            409, "This tool is no longer available for import. Check it in Settings."
        )
    try:
        result = await service.call_read(editor_id, selected, body.arguments)
    except LimitHit:
        raise
    except ConnectorPermissionError as exc:
        raise HTTPException(502, str(exc)) from None
    except Exception:
        # Upstream errors can contain private document or credential data.
        raise HTTPException(502, "The connected app could not read the requested item.") from None
    try:
        preview = document_body(import_preview(result), selected.remote_name)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    response.headers.update(_PRIVATE_HEADERS)
    return preview
