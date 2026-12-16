import asyncio
import socket
import ssl

import httpcore
import httpx
import pytest
from pydantic import SecretStr

from app.connectors.client import open_stdio_session
from app.connectors.network import (
    ConnectorDestinationError,
    DemoConnectorTransport,
    DemoDestinations,
)


@pytest.mark.parametrize(
    "target",
    [
        "http://mail.example.test/mcp",
        "https://mail.example.test.other.test/mcp",
        "https://127.0.0.1/mcp",
        "https://mail.example.test@other.test/mcp",
    ],
)
async def test_demo_transport_rejects_unapproved_requests(target: str):
    async with httpx.AsyncClient(
        transport=DemoConnectorTransport(DemoDestinations(["mail.example.test"]))
    ) as client:
        with pytest.raises(ConnectorDestinationError):
            await client.get(target)


@pytest.mark.parametrize("blocked", ["127.0.0.1", "169.254.169.254", "::1", "::ffff:10.0.0.1"])
async def test_demo_rejects_dns_with_any_nonpublic_answer(
    monkeypatch: pytest.MonkeyPatch, blocked: str
):
    async def resolve(*args, **kwargs):
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (blocked, 443)),
        ]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
    with pytest.raises(ConnectorDestinationError):
        await DemoDestinations(["mail.example.test"]).resolve("mail.example.test", 443)


async def test_demo_transport_pins_tcp_preserves_tls_and_blocks_redirect(
    monkeypatch: pytest.MonkeyPatch,
):
    observed = []

    class Stream(httpcore.AsyncMockStream):
        async def start_tls(self, ssl_context: ssl.SSLContext, server_hostname=None, timeout=None):
            assert ssl_context.check_hostname and ssl_context.verify_mode == ssl.CERT_REQUIRED
            observed.append(server_hostname)
            return self

    async def resolve(*args, **kwargs):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    async def connect(self, host, port, **kwargs):
        observed.append((host, port))
        return Stream(
            [
                b"HTTP/1.1 302 Found\r\nLocation: https://other.example.test/token\r\n"
                b"Content-Length: 0\r\n\r\n"
            ]
        )

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", connect)
    async with httpx.AsyncClient(
        transport=DemoConnectorTransport(DemoDestinations(["mail.example.test"])),
        follow_redirects=True,
    ) as client:
        with pytest.raises(ConnectorDestinationError):
            await client.get("https://mail.example.test/mcp")
    assert observed == [("93.184.216.34", 443), "mail.example.test"]


async def test_demo_blocks_stdio():
    from mcp import StdioServerParameters

    with pytest.raises(ValueError, match="only in local mode"):
        async with open_stdio_session(StdioServerParameters(command="unused"), demo_mode=True):
            pytest.fail("Demo mode started a stdio process.")


async def test_demo_uses_editor_scoped_connector_quota(monkeypatch: pytest.MonkeyPatch):
    from uuid import uuid4

    from app.core.config import Settings
    from app.security.limits import DemoLimits, LimitHit

    limits = DemoLimits(
        Settings(
            database_url=SecretStr("postgresql://localhost/test"),
            demo_mode=True,
            demo_connector_calls_per_minute=1,
        )
    )
    reservations = {}

    async def reserve(key, windows):
        assert windows == ((60, 1),)
        if key in reservations:
            raise LimitHit("rate", "At limit.", 60)
        reservations[key] = windows

    monkeypatch.setattr(limits, "_reserve", reserve)
    first, second = uuid4(), uuid4()
    await limits.connector(first)
    with pytest.raises(LimitHit) as exc:
        await limits.connector(first)
    assert exc.value.reason == "connector_rate" and exc.value.retry_after == 60
    await limits.connector(second)
    assert set(reservations) == {f"connector:{first}", f"connector:{second}"}


def test_demo_connector_owner_requires_editor_scope():
    from uuid import uuid4

    from fastapi import HTTPException, Request

    from app.api.connectors import owner
    from app.core.config import Settings
    from app.security.workspaces import WorkspaceScope, workspace_scope

    settings = Settings(database_url=SecretStr("postgresql://localhost/test"), demo_mode=True)
    request = Request({"type": "http"})
    editor_id = uuid4()
    for scope in (None, WorkspaceScope(), WorkspaceScope(admin=True, editor_id=editor_id)):
        token = workspace_scope.set(scope)
        try:
            with pytest.raises(HTTPException) as exc:
                owner(request, settings)
            assert exc.value.status_code == 403
        finally:
            workspace_scope.reset(token)
    token = workspace_scope.set(WorkspaceScope(editor_id=editor_id))
    try:
        assert owner(request, settings) == editor_id
    finally:
        workspace_scope.reset(token)
