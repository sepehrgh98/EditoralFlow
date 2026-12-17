"""Protocol smoke tests with the official SDK client."""

import asyncio
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import UUID

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from app import main
from app.agents.claim_extractor import ExtractedClaims
from app.main import create_app
from app.observability.ledger import Ledger
from tests.support.api import make_settings
from tests.support.fact_check import fact_check_steps
from tests.support.fakes import FakeAnswer, FakeCall, FakeLLM
from tests.support.reviews import JobRepository

READ_TOOLS = {
    "search_sources",
    "get_paper",
    "check_claims",
    "get_review",
    "list_reviews",
    "lookup_style_rule",
}


@pytest.fixture
def saved_reviews(monkeypatch: pytest.MonkeyPatch) -> JobRepository:
    class Repository(JobRepository):
        audit = AsyncMock()

        async def initialize(self) -> None:
            pass

    @asynccontextmanager
    async def checkpointer(_url: str) -> AsyncIterator[InMemorySaver]:
        yield InMemorySaver()

    @asynccontextmanager
    async def idle_worker(_worker: object) -> AsyncIterator[None]:
        yield

    repository = Repository()
    monkeypatch.setattr(main, "ReviewRepository", lambda _url, demo_mode: repository)
    monkeypatch.setattr(main, "open_review_checkpointer", checkpointer)
    monkeypatch.setattr(Ledger, "run", idle_worker)
    return repository


@pytest.mark.parametrize("allow_write", [False, True])
async def test_streamable_http_tool_contract(
    saved_reviews: JobRepository, allow_write: bool
) -> None:
    initial = await saved_reviews.create_review("A saved draft.")
    llm = FakeLLM(responder=fact_check_steps)
    settings = make_settings(database_url="unused", mcp_allow_write=allow_write)
    app = create_app(settings=settings, llm=llm)
    async with (
        asyncio.timeout(10),
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as http,
        streamable_http_client("http://localhost/mcp", http_client=http) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        assert tools.keys() == READ_TOOLS | ({"create_review"} if allow_write else set())
        for name in READ_TOOLS:
            annotations = tools[name].annotations
            assert annotations is not None and annotations.readOnlyHint

        search = await session.call_tool("search_sources", {"query": "statins", "k": 1})
        assert not search.isError and search.structuredContent is not None
        assert search.structuredContent["matches"][0]["doc_id"] == "101"
        style = await session.call_tool("lookup_style_rule", {"query": "STYLE-028"})
        assert not style.isError and style.structuredContent is not None
        assert style.structuredContent["rules"][0]["rule_id"] == "STYLE-028"
        listing = await session.call_tool("list_reviews", {})
        assert not listing.isError and listing.structuredContent is not None
        assert listing.structuredContent["reviews"][0]["id"] == str(initial.id)
        review = await session.call_tool("get_review", {"review_id": str(initial.id)})
        assert not review.isError and review.structuredContent is not None
        assert review.structuredContent["status"] == "queued"

        for name, arguments in [
            ("search_sources", {"query": "x" * 501}),
            ("search_sources", {"query": "statins", "k": 11}),
            ("lookup_style_rule", {"query": "x" * 501}),
            ("get_paper", {"doc_id": "x" * 129}),
            ("get_review", {"review_id": "invalid"}),
            ("list_reviews", {"limit": 100}),
            ("check_claims", {"article": "x" * 2001}),
        ]:
            assert (await session.call_tool(name, arguments)).isError
        assert llm.calls == []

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

        draft = "  A new draft.\n"
        created = await session.call_tool("create_review", {"article": draft})
        if allow_write:
            assert tools["create_review"].annotations
            assert tools["create_review"].annotations.readOnlyHint is False
            assert not created.isError and created.structuredContent is not None
            job_id = UUID(created.structuredContent["id"])
            assert (await saved_reviews.list_versions(job_id))[0].text == draft
            assert saved_reviews.jobs[job_id].status == "queued"
            assert (await session.call_tool("create_review", {"article": "x" * 20_001})).isError
            assert len(saved_reviews.jobs) == 2
        else:
            assert created.isError
            assert len(saved_reviews.jobs) == 1

        for name in ("approve", "override", "reject", "send_back"):
            assert (await session.call_tool(name, {})).isError
        assert (await http.get("http://localhost/health")).status_code == 200


@pytest.mark.parametrize("allow_write", [False, True])
async def test_stdio_discovers_and_calls_the_same_tools(tmp_path: Path, allow_write: bool) -> None:
    # A clean subprocess proves startup logs do not interfere with the protocol.
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.mcp"],
        cwd=Path(__file__).resolve().parents[2],
        env={
            "LLM_PROVIDER": "ollama",
            "CORPUS_PATH": str(tmp_path / "missing"),
            "REVIEW_INCLUDE_FACT_CHECK": "false",
            "DATABASE_URL": "",
            "DEMO_MODE": "false",
            "MCP_ALLOW_WRITE": str(allow_write),
        },
    )
    async with (
        asyncio.timeout(15),
        stdio_client(parameters) as (read, write),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        expected = READ_TOOLS | ({"create_review"} if allow_write else set())
        assert {tool.name for tool in (await session.list_tools()).tools} == expected
        result = await session.call_tool("lookup_style_rule", {"query": "STYLE-028"})
        assert not result.isError and result.structuredContent is not None
        assert result.structuredContent["rules"][0]["rule_id"] == "STYLE-028"


@pytest.mark.parametrize(("configured", "expected"), [(20, 5), (3, 3)])
async def test_claim_cap_applies_before_verification(configured: int, expected: int) -> None:
    draft = "Statins cut heart deaths."

    async def respond(call: FakeCall) -> FakeAnswer:
        if call.schema is ExtractedClaims:
            return {
                "claims": [
                    {
                        "text": f"Statins cut heart deaths in group {index}.",
                        "source_sentence": draft,
                    }
                    for index in range(8)
                ]
            }
        return await fact_check_steps(call)

    settings = make_settings(fact_check_max_claims=configured)
    llm = FakeLLM(responder=respond)
    app = create_app(settings=settings, llm=llm)
    async with (
        asyncio.timeout(10),
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as http,
        streamable_http_client("http://localhost/mcp", http_client=http) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        check = await session.call_tool("check_claims", {"article": draft})
        assert not check.isError and check.structuredContent is not None
        assert len(check.structuredContent["results"]) == expected
        assert len(llm.calls) == 1 + 2 * expected

        direct = await http.post("http://localhost/fact-check", json={"article": draft})
        assert direct.status_code == 200
        assert len(direct.json()["results"]) == min(8, configured)
