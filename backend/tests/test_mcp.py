"""Protocol smoke tests with the official SDK client."""

import asyncio
import sys
from pathlib import Path

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from app.main import create_app
from tests.fakes import FakeLLM
from tests.test_api import make_settings
from tests.test_api_fact_check import fact_check_steps

READ_TOOLS = {
    "search_sources",
    "get_paper",
    "check_claims",
    "get_review",
    "list_reviews",
    "lookup_style_rule",
}


async def test_streamable_http_discovers_and_calls_read_tools() -> None:
    llm = FakeLLM(responder=fact_check_steps)
    app = create_app(settings=make_settings(), llm=llm)
    async with (
        asyncio.timeout(10),
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as http,
        streamable_http_client("http://localhost/mcp", http_client=http) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        assert tools.keys() == READ_TOOLS
        assert all(tool.annotations and tool.annotations.readOnlyHint for tool in tools.values())

        paper = await session.call_tool("get_paper", {"doc_id": "101"})
        assert not paper.isError and paper.structuredContent is not None

        check = await session.call_tool("check_claims", {"article": "Statins cut heart deaths."})
        assert not check.isError and check.structuredContent is not None
        [claim] = check.structuredContent["results"]
        [citation] = claim["verdict"]["citations"]
        assert citation == paper.structuredContent["sentences"][citation["sentence_index"]]
        assert len(llm.calls) == 3

        assert (await session.call_tool("get_paper", {})).isError
        unknown = await session.call_tool("get_paper", {"doc_id": "missing"})
        assert unknown.isError and "not found" in str(unknown.content)

        forbidden = await session.call_tool("approve", {})
        assert forbidden.isError
        assert (await http.get("http://localhost/health")).status_code == 200


async def test_stdio_discovers_and_calls_the_same_tools(tmp_path: Path) -> None:
    # A clean subprocess proves startup logs do not interfere with the protocol.
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp"],
        cwd=Path(__file__).resolve().parents[1],
        env={
            "LLM_PROVIDER": "ollama",
            "CORPUS_PATH": str(tmp_path / "missing"),
            "REVIEW_INCLUDE_FACT_CHECK": "false",
            "DATABASE_URL": "",
        },
    )
    async with (
        asyncio.timeout(15),
        stdio_client(parameters) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        assert {tool.name for tool in (await session.list_tools()).tools} == READ_TOOLS
        result = await session.call_tool("lookup_style_rule", {"query": "STYLE-028"})
        assert not result.isError and result.structuredContent is not None
        assert result.structuredContent["rules"][0]["rule_id"] == "STYLE-028"
