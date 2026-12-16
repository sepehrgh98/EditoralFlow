"""Internal, short-lived MCP client sessions. No tools are exposed to the model here."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import timedelta
from ipaddress import ip_address
from os import devnull
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.auth.utils import extract_field_from_www_auth
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from .network import DemoConnectorTransport, DemoDestinations

REQUEST_TIMEOUT = 15


class ConnectorPermissionError(Exception):
    """The app rejected a call because the saved sign-in lacks a permission."""

    def __init__(self) -> None:
        super().__init__(
            "The connected app refused this request because its sign-in lacks a required "
            "permission. Check the connection in Settings."
        )


def validate_http_endpoint(url: str) -> None:
    try:
        endpoint = urlsplit(url)
        port = endpoint.port
    except ValueError:
        raise ValueError("Invalid MCP HTTP endpoint.") from None
    if (
        endpoint.scheme not in {"http", "https"}
        or not endpoint.hostname
        or endpoint.username is not None
        or endpoint.password is not None
        or endpoint.fragment
        or port == 0
    ):
        raise ValueError("Use an MCP HTTP endpoint without credentials or a fragment.")


def validate_oauth_url(url: str) -> None:
    validate_http_endpoint(url)
    parsed = urlsplit(url)
    if parsed.scheme == "https" or parsed.hostname == "localhost":
        return
    try:
        if parsed.hostname is not None and ip_address(parsed.hostname).is_loopback:
            return
    except ValueError:
        pass
    raise ValueError("OAuth requires HTTPS outside loopback.")


async def _validate_oauth_request(request: httpx.Request) -> None:
    validate_oauth_url(str(request.url))


async def refuse_scope_challenge(response: httpx.Response) -> None:
    """Stop before the SDK starts a new browser sign-in in the middle of a saved session."""
    if (
        response.status_code == 403
        and extract_field_from_www_auth(response, "error") == "insufficient_scope"
    ):
        raise ConnectorPermissionError


@asynccontextmanager
async def open_http_session(
    url: str,
    *,
    auth: httpx.Auth | None = None,
    initialize_timeout: int = REQUEST_TIMEOUT,
    destinations: DemoDestinations | None = None,
    oauth_request_hook: Callable[[httpx.Request], Awaitable[None]] | None = None,
    response_hook: Callable[[httpx.Response], Awaitable[None]] | None = None,
) -> AsyncIterator[ClientSession]:
    validate_http_endpoint(url)
    request_hooks: list[Callable[[httpx.Request], Awaitable[None]]] = (
        [_validate_oauth_request] if auth is not None else []
    )
    if oauth_request_hook is not None:
        request_hooks.append(oauth_request_hook)
    async with (
        httpx.AsyncClient(
            auth=auth,
            timeout=REQUEST_TIMEOUT,
            trust_env=False,
            event_hooks={
                "request": request_hooks,
                "response": [response_hook] if response_hook is not None else [],
            },
            transport=DemoConnectorTransport(destinations) if destinations is not None else None,
        ) as http,
        streamable_http_client(url, http_client=http) as (reader, writer, _),
        ClientSession(
            reader, writer, read_timeout_seconds=timedelta(seconds=initialize_timeout)
        ) as session,
    ):
        await session.initialize()
        yield session


@asynccontextmanager
async def open_stdio_session(
    server: StdioServerParameters, *, demo_mode: bool
) -> AsyncIterator[ClientSession]:
    if demo_mode:
        raise ValueError("Stdio connectors are available only in local mode.")
    with open(devnull, "w") as stderr:
        async with (
            stdio_client(server, errlog=stderr) as (reader, writer),
            ClientSession(
                reader, writer, read_timeout_seconds=timedelta(seconds=REQUEST_TIMEOUT)
            ) as session,
        ):
            await session.initialize()
            yield session
