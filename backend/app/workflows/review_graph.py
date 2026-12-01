"""The review graph: Prepare draft -> Grammar and Style (and optionally Fact-check) in
parallel -> Merge results."""

import logging

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agents.editor_in_chief import EditorInChief
from app.agents.grammar import GrammarAgent
from app.agents.style import StyleAgent
from app.agents.style_guide import StyleGuideAgent
from app.core.tracing import graph_tracing
from app.llm.base import LLMClient, Usage
from app.models.review import EditorialReviewResponse, ReviewResponse
from app.workflows.editor_pause import await_editor
from app.workflows.editorial_brief import build_editorial_brief
from app.workflows.fact_check_graph import (
    DEFAULT_MAX_CONCURRENCY,
    FactCheckGraph,
    run_fact_check,
)
from app.workflows.review_retries import EDITORIAL_RETRY_POLICY, editorial_step
from app.workflows.state import ReviewInput, ReviewState, ReviewUpdate

logger = logging.getLogger(__name__)

type ReviewGraph = CompiledStateGraph[ReviewState, None, ReviewInput, ReviewState]


def prepare_draft(state: ReviewInput) -> ReviewUpdate:
    """Tidy the article before the agents see it."""
    article = state["article"].replace("\r\n", "\n").replace("\r", "\n").strip()
    return {"article": article}


def _log_usage(state: ReviewState) -> None:
    usage = state["usage"]
    cost = sum(u.cost_usd or 0.0 for u in usage)
    logger.info(
        "review done calls=%d tokens=%d llm_time=%.0fms cost=$%.6f",
        len(usage),
        sum(u.total_tokens for u in usage),
        sum(u.latency_ms for u in usage),
        cost,
    )


def merge_results(state: ReviewState) -> ReviewUpdate:
    _log_usage(state)
    grammar_result = state.get("grammar_result")
    style_result = state.get("style_result")
    if grammar_result is None or style_result is None:
        raise RuntimeError("Quick review finished without grammar and style results.")
    response = ReviewResponse(
        grammar_result=grammar_result,
        style_result=style_result,
        fact_check_result=state.get("fact_check_result"),
    )
    return {"response": response}


def merge_editorial_results(state: ReviewState) -> ReviewUpdate:
    _log_usage(state)
    return {
        "response": EditorialReviewResponse(
            grammar_result=state.get("grammar_result"),
            style_result=state.get("style_guide_result") or state.get("style_result"),
            fact_check_result=state.get("fact_check_result"),
            failed_sections=state["failed_sections"],
            brief=state.get("editorial_brief"),
            summary=state.get("editorial_summary"),
        )
    }


def build_review_graph(
    llm: LLMClient,
    fact_check: FactCheckGraph | None = None,
    *,
    fact_check_max_concurrency: int = DEFAULT_MAX_CONCURRENCY,
    checkpointer: BaseCheckpointSaver | None = None,
    editorial: bool = False,
    style_guide: StyleGuideAgent | None = None,
) -> ReviewGraph:
    """Build and compile the graph once; it can then run any number of reviews.

    With `fact_check`, the fact-check graph runs as a third parallel branch (ADR 0010).
    """
    grammar_agent = GrammarAgent(llm)
    style_agent = StyleAgent(llm)

    async def grammar(state: ReviewState) -> ReviewUpdate:
        result = await grammar_agent.review(state["article"])
        return {"grammar_result": result.content, "usage": [result.usage]}

    async def style(state: ReviewState) -> ReviewUpdate:
        if editorial and style_guide is not None:
            guided = await style_guide.review(state["article"])
            return {"style_guide_result": guided.content, "usage": [guided.usage]}
        result = await style_agent.review(state["article"])
        return {"style_result": result.content, "usage": [result.usage]}

    graph = StateGraph(ReviewState, input_schema=ReviewInput)
    graph.add_node("prepare_draft", prepare_draft)
    if editorial:
        editor = EditorInChief(llm)

        async def summarize(state: ReviewState) -> ReviewUpdate:
            brief = state.get("editorial_brief")
            if brief is None:
                raise RuntimeError("Editorial review finished without a to-do list.")
            result = await editor.summarize(brief, state["failed_sections"])
            return {"editorial_summary": result.content.summary, "usage": [result.usage]}

        graph.add_node("editorial_brief", build_editorial_brief)
        graph.add_node(
            "editor_in_chief",
            editorial_step("editor_in_chief", summarize),
            retry_policy=EDITORIAL_RETRY_POLICY,
        )
        graph.add_node(
            "grammar", editorial_step("grammar", grammar), retry_policy=EDITORIAL_RETRY_POLICY
        )
        graph.add_node("style", editorial_step("style", style), retry_policy=EDITORIAL_RETRY_POLICY)
        graph.add_node("merge_results", merge_editorial_results)
    else:
        graph.add_node("grammar", grammar)
        graph.add_node("style", style)
        graph.add_node("merge_results", merge_results)
    branches = ["grammar", "style"]

    if fact_check is not None:
        fact_check_graph = fact_check

        async def fact_check_branch(state: ReviewState) -> ReviewUpdate:
            result, usage = await run_fact_check(
                fact_check_graph, state["article"], max_concurrency=fact_check_max_concurrency
            )
            return {"fact_check_result": result, "usage": usage}

        if editorial:
            graph.add_node(
                "fact_check",
                editorial_step("fact_check", fact_check_branch),
                retry_policy=EDITORIAL_RETRY_POLICY,
            )
        else:
            graph.add_node("fact_check", fact_check_branch)
        branches.append("fact_check")

    graph.add_edge(START, "prepare_draft")
    # Several edges out of one node: LangGraph runs the branches at the same time
    for branch in branches:
        graph.add_edge("prepare_draft", branch)
    if editorial:
        graph.add_edge(branches, "editorial_brief")
        graph.add_edge("editorial_brief", "editor_in_chief")
        graph.add_edge("editor_in_chief", "merge_results")
    else:
        graph.add_edge(branches, "merge_results")
    if editorial:
        graph.add_node("await_editor", await_editor)
        graph.add_edge("merge_results", "await_editor")
        graph.add_edge("await_editor", END)
    else:
        graph.add_edge("merge_results", END)

    return graph.compile(checkpointer=checkpointer)


async def run_review(graph: ReviewGraph, article: str) -> tuple[ReviewResponse, list[Usage]]:
    """Run one review. Returns the response and the usage of every LLM call."""
    with graph_tracing():
        final = await graph.ainvoke(
            {"article": article}, config={"run_name": "EditoralFlow Review"}
        )
    response = final["response"]
    assert isinstance(response, ReviewResponse)
    return response, final["usage"]
