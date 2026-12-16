"""Discover outside tools and maintain their editor-reviewed metadata."""

from asyncio import timeout
from collections.abc import Sequence
from dataclasses import dataclass
from hashlib import sha256
from json import dumps
from re import sub
from typing import Literal
from unicodedata import category
from uuid import UUID

from langsmith import tracing_context
from mcp import ClientSession, types
from psycopg import AsyncConnection
from psycopg.rows import class_row
from psycopg.types.json import Jsonb
from pydantic import JsonValue, SecretStr

from app.security.injection_detector import InjectionDetector
from app.security.untrusted import untrusted

from .client import REQUEST_TIMEOUT
from .oauth import ConnectorOAuth

_MAX_TOOLS = 100
_MAX_PAGES = 10
_MAX_DESCRIPTION = 600
_MAX_TOOL_BYTES = 65_536


class ToolDiscoveryError(Exception):
    """The outside server returned an unusable catalog."""


@dataclass(frozen=True)
class ConnectorTool:
    connection_id: UUID
    remote_name: str
    description: str
    input_schema: dict[str, object]
    fingerprint: str
    read_only_hint: bool
    read_confirmed: bool
    enabled: bool
    needs_review: bool
    instruction_warning: bool
    definition_current: bool = True

    @property
    def allows_read(self) -> bool:
        return self.enabled and self.access == "read" and self.definition_current

    @property
    def allows_write(self) -> bool:
        return self.enabled and self.access == "write" and self.definition_current

    @property
    def origin(self) -> UUID:
        return self.connection_id

    @property
    def name(self) -> str:
        # Fit model-provider tool name constraints while keeping MCP's original name for dispatch.
        slug = sub(r"[^A-Za-z0-9_-]", "_", self.remote_name)[:10]
        digest = sha256(self.remote_name.encode()).hexdigest()[:16]
        return f"app_{self.connection_id.hex}_{slug}_{digest}"

    @property
    def access(self) -> Literal["read", "write"]:
        return "read" if self.read_only_hint and self.read_confirmed else "write"

    @property
    def untrusted_description(self) -> str:
        return untrusted(self.description)


def describe_tool(connection_id: UUID, tool: types.Tool) -> ConnectorTool:
    # Hash the exact description and schema before shortening text for display.
    if (
        not tool.name
        or len(tool.name) > 128
        or any(category(char).startswith("C") for char in tool.name)
    ):
        raise ToolDiscoveryError("The MCP catalog contains an invalid tool name.")
    try:
        canonical = dumps(
            [tool.name, tool.description, tool.inputSchema],
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    except (ValueError, TypeError, RecursionError):
        raise ToolDiscoveryError("The MCP catalog contains an invalid input schema.") from None
    if len(canonical) > _MAX_TOOL_BYTES:
        raise ToolDiscoveryError("The MCP catalog contains an oversized tool definition.")
    description = "".join(
        char
        for char in (tool.description or "")
        if char in "\n\t" or not category(char).startswith("C")
    )
    return ConnectorTool(
        connection_id=connection_id,
        remote_name=tool.name,
        description=description[:_MAX_DESCRIPTION],
        input_schema=tool.inputSchema,
        fingerprint=sha256(canonical).hexdigest(),
        read_only_hint=tool.annotations is not None and tool.annotations.readOnlyHint is True,
        read_confirmed=False,
        enabled=False,
        needs_review=False,
        instruction_warning=False,
    )


async def _list_remote(session: ClientSession) -> list[types.Tool]:
    tools: dict[str, types.Tool] = {}
    cursor = None
    cursors: set[str] = set()
    for _ in range(_MAX_PAGES):
        result = await session.list_tools(params=types.PaginatedRequestParams(cursor=cursor))
        for tool in result.tools:
            if tool.name in tools or len(tools) >= _MAX_TOOLS:
                raise ToolDiscoveryError("The MCP catalog is too large or has duplicate tools.")
            tools[tool.name] = tool
        cursor = result.nextCursor
        if cursor is None:
            return list(tools.values())
        if cursor in cursors:
            break
        cursors.add(cursor)
    raise ToolDiscoveryError("The MCP catalog did not finish pagination.")


class ConnectorTools:
    def __init__(
        self, database_url: SecretStr, oauth: ConnectorOAuth, detector: InjectionDetector
    ) -> None:
        self._database_url = database_url
        self._oauth = oauth
        self._detector = detector

    async def refresh(self, owner: UUID | None, connection_id: UUID) -> list[ConnectorTool]:
        # OAuth sessions hold the per-connection lock through reconciliation, so concurrent
        # discoveries cannot replace a newer snapshot with an older one.
        async with self._oauth.session(owner, connection_id) as session:
            remote = await _list_remote(session)
            tools = [describe_tool(connection_id, tool) for tool in remote]
            current = {
                tool.remote_name: tool for tool in await self.list_tools(owner, connection_id)
            }
            warnings: dict[str, bool] = {}
            with tracing_context(enabled=False):
                for original, tool in zip(remote, tools, strict=True):
                    previous = current.get(tool.remote_name)
                    if previous is not None and previous.fingerprint == tool.fingerprint:
                        warnings[tool.remote_name] = previous.instruction_warning
                    else:
                        # BaseAgent wraps the candidate passage using the shared untrusted helper.
                        raw_description = (original.description or "")[:_MAX_DESCRIPTION]
                        matches, _ = await self._detector.detect(raw_description)
                        warnings[tool.remote_name] = bool(matches)
            return await self._reconcile(owner, connection_id, tools, warnings)

    async def list_tools(self, owner: UUID | None, connection_id: UUID) -> list[ConnectorTool]:
        async with (
            await AsyncConnection.connect(
                self._database_url.get_secret_value(), connect_timeout=5
            ) as conn,
            conn.cursor(row_factory=class_row(ConnectorTool)) as cursor,
        ):
            await cursor.execute(
                """
                SELECT t.* FROM connector_tools t JOIN connector_connections c
                ON c.id = t.connection_id
                WHERE c.id = %s AND c.editor_id IS NOT DISTINCT FROM %s
                ORDER BY (t.read_confirmed AND t.read_only_hint) DESC, t.remote_name
                """,
                (connection_id, owner),
            )
            return await cursor.fetchall()

    async def _reconcile(
        self,
        owner: UUID | None,
        connection_id: UUID,
        tools: Sequence[ConnectorTool],
        warnings: dict[str, bool],
    ) -> list[ConnectorTool]:
        async with await AsyncConnection.connect(
            self._database_url.get_secret_value(), connect_timeout=5
        ) as conn:
            owned = await conn.execute(
                """
                SELECT id FROM connector_connections
                WHERE id = %s AND editor_id IS NOT DISTINCT FROM %s
                FOR UPDATE
                """,
                (connection_id, owner),
            )
            if await owned.fetchone() is None:
                raise ToolDiscoveryError("Connection no longer exists.")
            await conn.execute(
                """
                DELETE FROM connector_tools WHERE connection_id = %s
                AND NOT (remote_name = ANY(%s))
                """,
                (connection_id, [tool.remote_name for tool in tools]),
            )
            async with conn.cursor() as cursor:
                await cursor.executemany(
                    """
                    INSERT INTO connector_tools (
                        connection_id, remote_name, description, input_schema, fingerprint,
                        read_only_hint, instruction_warning
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (connection_id, remote_name) DO UPDATE SET
                        description = EXCLUDED.description,
                        input_schema = EXCLUDED.input_schema,
                        fingerprint = EXCLUDED.fingerprint,
                        read_only_hint = EXCLUDED.read_only_hint,
                        instruction_warning = EXCLUDED.instruction_warning,
                        enabled = false,
                        read_confirmed = false,
                        needs_review = true,
                        definition_current = true
                    WHERE NOT connector_tools.definition_current
                        OR (connector_tools.fingerprint, connector_tools.read_only_hint)
                        IS DISTINCT FROM (EXCLUDED.fingerprint, EXCLUDED.read_only_hint)
                    """,
                    [
                        (
                            connection_id,
                            tool.remote_name,
                            tool.description,
                            Jsonb(tool.input_schema),
                            tool.fingerprint,
                            tool.read_only_hint,
                            warnings[tool.remote_name],
                        )
                        for tool in tools
                    ],
                )
        return await self.list_tools(owner, connection_id)

    async def call_read(
        self, owner: UUID | None, tool: ConnectorTool, arguments: dict[str, JsonValue]
    ) -> types.CallToolResult:
        if not tool.allows_read:
            raise ToolDiscoveryError("This connector tool is unavailable.")
        return await self._call_pinned(owner, tool, arguments, read=True)

    async def admit_write(self, owner: UUID | None) -> None:
        await self._oauth.reserve(owner)

    async def run_approved_write(
        self,
        owner: UUID | None,
        connection_id: UUID,
        remote_name: str,
        fingerprint: str,
        read_only_hint: bool,
        arguments: dict[str, JsonValue],
    ) -> types.CallToolResult:
        for tool in await self.list_tools(owner, connection_id):
            if (
                tool.remote_name == remote_name
                and tool.fingerprint == fingerprint
                and tool.read_only_hint == read_only_hint
                and tool.allows_write
            ):
                return await self._call_pinned(owner, tool, arguments, read=False)
        raise ToolDiscoveryError("This connector action is unavailable.")

    async def _call_pinned(
        self,
        owner: UUID | None,
        tool: ConnectorTool,
        arguments: dict[str, JsonValue],
        *,
        read: bool,
    ) -> types.CallToolResult:
        async with (
            timeout(REQUEST_TIMEOUT),
            self._oauth.session(owner, tool.connection_id, admitted=not read) as session,
        ):
            live = next(
                (entry for entry in await _list_remote(session) if entry.name == tool.remote_name),
                None,
            )
            try:
                current = describe_tool(tool.connection_id, live) if live is not None else None
            except ToolDiscoveryError:
                current = None
            if (
                current is None
                or current.fingerprint != tool.fingerprint
                or current.read_only_hint != tool.read_only_hint
            ):
                await self._invalidate(owner, tool)
                raise ToolDiscoveryError("The connector tool changed. Refresh it in Settings.")
            async with await AsyncConnection.connect(
                self._database_url.get_secret_value(), connect_timeout=5
            ) as conn:
                # Keep the approved policy in force through dispatch. A concurrent switch
                # or disconnect waits for the already-authorized call to finish.
                approved = await conn.execute(
                    """
                    SELECT t.remote_name FROM connector_tools t
                    JOIN connector_connections c ON c.id = t.connection_id
                    WHERE c.editor_id IS NOT DISTINCT FROM %s AND t.connection_id = %s
                        AND t.remote_name = %s AND t.fingerprint = %s
                        AND t.enabled AND t.definition_current AND t.read_only_hint = %s
                        AND (t.read_confirmed AND t.read_only_hint) = %s
                    FOR SHARE OF t
                    """,
                    (
                        owner,
                        tool.connection_id,
                        tool.remote_name,
                        tool.fingerprint,
                        tool.read_only_hint,
                        read,
                    ),
                )
                if await approved.fetchone() is None:
                    raise ToolDiscoveryError("This connector tool is unavailable.")
                # This is an untrusted result. Parse the MCP envelope without running
                # server-supplied JSON Schema validation over the returned text.
                request = types.CallToolRequest(
                    params=types.CallToolRequestParams(name=tool.remote_name, arguments=arguments)
                )
                return await session.send_request(
                    types.ClientRequest(request), types.CallToolResult
                )

    async def _invalidate(self, owner: UUID | None, tool: ConnectorTool) -> None:
        async with await AsyncConnection.connect(
            self._database_url.get_secret_value(), connect_timeout=5
        ) as conn:
            await conn.execute(
                """
                UPDATE connector_tools t SET definition_current = false, needs_review = true,
                    enabled = false, read_confirmed = false
                FROM connector_connections c
                WHERE c.id = t.connection_id AND c.editor_id IS NOT DISTINCT FROM %s
                    AND t.connection_id = %s AND t.remote_name = %s AND t.fingerprint = %s
                """,
                (owner, tool.connection_id, tool.remote_name, tool.fingerprint),
            )

    async def review(
        self,
        owner: UUID | None,
        connection_id: UUID,
        remote_name: str,
        *,
        fingerprint: str,
        read_only_hint: bool,
        confirm_read_only: bool,
        enabled: bool,
    ) -> ConnectorTool | None:
        if confirm_read_only and not read_only_hint:
            raise ValueError("Only a tool with a read-only hint can be confirmed as read-only.")
        async with (
            await AsyncConnection.connect(
                self._database_url.get_secret_value(), connect_timeout=5
            ) as conn,
            conn.cursor(row_factory=class_row(ConnectorTool)) as cursor,
        ):
            await cursor.execute(
                """
                UPDATE connector_tools t
                SET read_confirmed = %s AND t.read_only_hint, enabled = %s, needs_review = false
                FROM connector_connections c
                WHERE c.id = t.connection_id AND c.id = %s
                    AND c.editor_id IS NOT DISTINCT FROM %s AND t.remote_name = %s
                    AND t.fingerprint = %s AND t.read_only_hint = %s AND t.definition_current
                RETURNING t.*
                """,
                (
                    confirm_read_only,
                    enabled,
                    connection_id,
                    owner,
                    remote_name,
                    fingerprint,
                    read_only_hint,
                ),
            )
            return await cursor.fetchone()
