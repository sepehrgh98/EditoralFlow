"""Internal, short-lived MCP client sessions. No tools are exposed to the model here."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from os import devnull
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

REQUEST_TIMEOUT = 15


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


@asynccontextmanager
async def open_http_session(
    url: str, *, auth: httpx.Auth | None = None
) -> AsyncIterator[ClientSession]:
    validate_http_endpoint(url)
    async with (
        httpx.AsyncClient(auth=auth, timeout=REQUEST_TIMEOUT, trust_env=False) as http,
        streamable_http_client(url, http_client=http) as (reader, writer, _),
        ClientSession(
            reader, writer, read_timeout_seconds=timedelta(seconds=REQUEST_TIMEOUT)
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
