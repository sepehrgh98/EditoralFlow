"""Exercise the shared catalog directly with fixtures and scripted model answers."""

from uuid import uuid4

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import ValidationError

from app.agents.style_guide import load_style_guide
from app.retrieval.bm25 import BM25Retriever
from app.retrieval.corpus import Corpus
from app.tools.catalog import build_tools
from app.tools.registry import ToolError
from app.workflows.fact_check_graph import build_fact_check_graph
from app.workflows.review_graph import build_review_graph
from tests.support.api import by_agent
from tests.support.fact_check import fact_check_steps
from tests.support.fakes import FakeLLM
from tests.support.reviews import JobRepository


async def test_shared_read_tools_use_existing_sources_and_reviews(corpus: Corpus) -> None:
    retriever = BM25Retriever(corpus)
    guide = load_style_guide()
    repository = JobRepository()
    job = await repository.create_review("Statins cut heart deaths.")
    llm = FakeLLM(responder=fact_check_steps)
    review_graph = build_review_graph(
        FakeLLM(responder=by_agent), checkpointer=InMemorySaver(), editorial=True
    )
    await review_graph.ainvoke(
        {"article": "Statins cut heart deaths."},
        {"configurable": {"thread_id": str(job.id)}},
    )
    assert await repository.transition(job.id, expected="queued", status="waiting_for_editor")
    registry = build_tools(
        corpus=corpus,
        retriever=retriever,
        fact_check_graph=build_fact_check_graph(llm, retriever),
        fact_check_max_concurrency=1,
        repository=repository,
        review_graph=review_graph,
        style_guide=guide,
        style_retriever=BM25Retriever(guide),
    )
    tools = registry.list_tools()
    assert {tool.name for tool in tools} == {
        "search_sources",
        "get_paper",
        "check_claims",
        "get_review",
        "list_reviews",
        "lookup_style_rule",
    }
    assert all(tool.access == "read" for tool in tools)
    assert {tool.name for tool in registry.list_tools(allow_write=True)} == {
        *(tool.name for tool in tools),
        "create_review",
    }

    search = await registry.call("search_sources", {"query": "statin mortality", "k": 1})
    [match] = search.model_dump()["matches"]
    assert match["doc_id"] == "101"
    paper = await registry.call("get_paper", {"doc_id": match["doc_id"]})
    checked = await registry.call("check_claims", {"article": "Statins cut heart deaths."})
    [result] = checked.model_dump()["results"]
    assert result["verdict"]["label"] == "supported"
    [citation] = result["verdict"]["citations"]
    assert citation == paper.model_dump()["sentences"][citation["sentence_index"]]
    assert len(llm.calls) == 3

    review = (await registry.call("get_review", {"review_id": str(job.id)})).model_dump()
    assert review["status"] == "waiting_for_editor"
    assert review["results"]["summary"] == "Inspect the items before approving the draft."
    assert review["versions"][0]["text"] == "Statins cut heart deaths."
    assert review["decisions"] == []
    listed = (await registry.call("list_reviews", {})).model_dump()
    assert listed["reviews"][0]["id"] == job.id
    assert listed["reviews"][0]["preview"] == review["versions"][0]["text"]

    exact = (await registry.call("lookup_style_rule", {"query": "style-028"})).model_dump()
    [rule] = exact["rules"]
    original = guide.get("STYLE-028")
    assert original is not None
    assert rule == {"rule_id": original.doc_id, "title": original.title, "text": original.text}
    topic = (await registry.call("lookup_style_rule", {"query": "utilize"})).model_dump()
    assert rule in topic["rules"]

    with pytest.raises(ToolError, match="Review not found"):
        await registry.call("get_review", {"review_id": str(uuid4())})
    with pytest.raises(ToolError, match="Paper .* was not found"):
        await registry.call("get_paper", {"doc_id": "missing"})
    with pytest.raises(ValidationError):
        await registry.call("check_claims", {"article": " "})
    with pytest.raises(ToolError, match="unavailable"):
        await registry.call("approve", {"review_id": str(job.id)}, allow_write=True)


async def test_builtin_registry_rejects_connector_tools_even_with_writes_enabled():
    from dataclasses import replace

    from app.tools.registry import ToolInput, ToolRegistry, define_tool

    async def call(value: ToolInput) -> ToolInput:
        pytest.fail("The built-in registry dispatched a connector tool.")

    connector = replace(
        define_tool("app_test_tool", "Outside tool", "read", ToolInput, ToolInput, call),
        origin=uuid4(),
    )
    registry = ToolRegistry(connector)
    assert registry.list_tools(allow_write=True) == ()
    with pytest.raises(ToolError, match="unavailable"):
        await registry.call(connector.name, {}, allow_write=True)
