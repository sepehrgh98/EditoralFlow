"""Expose the shared tool catalog through the official MCP SDK."""

import logging
from typing import Any

from pydantic import ValidationError
from starlette.types import Receive, Scope, Send

from app.llm.base import LLMError
from app.llm.context import call_context
from app.security.audit import AuditRepository, mcp_actor
from app.security.limits import DemoLimits, LimitHit
from app.security.workspaces import workspace_id
from app.tools.registry import ToolError, ToolRegistry
from mcp import types
from mcp.server import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings

logger = logging.getLogger(__name__)


def create_server(
    registry: ToolRegistry,
    *,
    allow_write: bool = False,
    audit: AuditRepository | None = None,
    limits: DemoLimits | None = None,
) -> Server:
    server = Server("EditoralFlow")

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return [
            types.Tool(
                name=tool.name,
                description=tool.description,
                inputSchema=tool.input_model.model_json_schema(),
                outputSchema=tool.output_model.model_json_schema(mode="serialization"),
                annotations=types.ToolAnnotations(readOnlyHint=tool.access == "read"),
            )
            for tool in registry.list_tools(allow_write=allow_write)
        ]

    @server.call_tool()
    async def call_tool(
        name: str, arguments: dict[str, Any]
    ) -> dict[str, Any] | types.CallToolResult:
        try:
            with call_context(source="mcp"), mcp_actor():
                if audit is not None:
                    known = {tool.name for tool in registry.list_tools(allow_write=allow_write)}
                    await audit.record(
                        "mcp_tool", details={"tool": name if name in known else "unknown"}
                    )
                article = arguments.get("article")
                if limits is not None and isinstance(article, str):
                    try:
                        if name == "create_review" and allow_write:
                            await limits.review(workspace_id(), article)
                        elif name == "check_claims":
                            limits.draft_size(article)
                            await limits.budget()
                    except LimitHit as hit:
                        await limits.record_hit(hit)
                        raise ToolError(hit.message) from hit
                result = await registry.call(name, arguments, allow_write=allow_write)
            return result.model_dump(mode="json")
        except ToolError as exc:
            message = str(exc)
        except ValidationError:
            message = "Invalid tool arguments or result."
        except LLMError:
            message = "The model could not complete the fact-check."
        except Exception:
            logger.exception("MCP tool %s failed", name)
            message = "The tool could not complete the request."
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=message)],
            isError=True,
        )

    return server


def create_http_manager(
    registry: ToolRegistry,
    *,
    allow_write: bool = False,
    audit: AuditRepository | None = None,
    limits: DemoLimits | None = None,
) -> StreamableHTTPSessionManager:
    return StreamableHTTPSessionManager(
        create_server(registry, allow_write=allow_write, audit=audit, limits=limits),
        stateless=True,
        json_response=True,
        security_settings=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[
                "localhost",
                "localhost:*",
                "127.0.0.1",
                "127.0.0.1:*",
                "[::1]",
                "[::1]:*",
            ],
            allowed_origins=["http://localhost:*", "http://127.0.0.1:*", "http://[::1]:*"],
        ),
    )


class MCPHTTP:
    """Use the session manager owned by the enclosing FastAPI lifespan."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        manager: StreamableHTTPSessionManager = scope["app"].state.mcp_http
        await manager.handle_request(scope, receive, send)
