import sys
from pathlib import Path

import pytest
from mcp import StdioServerParameters

from app.connectors.client import open_stdio_session, validate_http_endpoint

BACKEND = Path(__file__).resolve().parents[2]


async def test_connector_client_initializes_and_reads_fixture():
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "tests.fixtures.mcp_mailbox", "--stdio"],
        cwd=BACKEND,
    )
    async with open_stdio_session(server, demo_mode=False) as session:
        tools = {tool.name for tool in (await session.list_tools()).tools}
        assert {"get_message", "get_document", "send_message"} <= tools
        result = await session.call_tool("get_message", {"item_id": "task-01"})
        assert not result.isError
        assert result.structuredContent is not None
        assert result.structuredContent["title"] == "Source packet"

    with pytest.raises(ValueError, match="only in local mode"):
        async with open_stdio_session(server, demo_mode=True):
            pytest.fail("Demo mode started a stdio connector.")


@pytest.mark.parametrize(
    "url",
    [
        "file:///tmp/example",
        "https://editor:password@example.invalid/mcp",
        "https://example.invalid:bad/mcp",
        "https://example.invalid/mcp#fragment",
    ],
)
def test_connector_http_endpoint_rejects_invalid_urls(url: str):
    with pytest.raises(ValueError):
        validate_http_endpoint(url)
