"""The review graph: Prepare draft -> Grammar and Style (and optionally Fact-check) in
parallel -> Merge results."""

import logging
from collections.abc import Collection
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Overwrite

from app.agents.editor_in_chief import EditorInChief
from app.agents.finding_critic import FindingCritic
from app.agents.grammar import GrammarAgent
from app.agents.revise import ReviseAgent
from app.agents.style import StyleAgent
from app.agents.style_guide import StyleGuideAgent
from app.core.tracing import graph_tracing
from app.llm.base import LLMClient, Usage
from app.llm.context import call_context, llm_call_context
from app.memory.findings import kept_by_revision, review_findings
from app.models.review import EditorialReviewResponse, ReviewResponse
from app.security.audit import AuditRepository
from app.security.injection_detector import InjectionDetector
from app.workflows.editor_pause import await_editor
from app.workflows.editorial_brief import build_editorial_brief
from app.workflows.fact_check_graph import (
    DEFAULT_MAX_CONCURRENCY,
    FactCheckGraph,
    run_fact_check,
)
from app.workflows.review_retries import EDITORIAL_RETRY_POLICY, editorial_step
from app.workflows.review_revisions import RevisionStore, revision_targets
from app.workflows.state import ReviewInput, ReviewState, ReviewUpdate

logger = logging.getLogger(__name__)

type ReviewGraph = CompiledStateGraph[ReviewState, None, ReviewInput, ReviewState]


def prepare_draft(state: ReviewInput) -> ReviewInput:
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
            instruction_warnings=state.get("instruction_warnings", []),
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
    revision_store: RevisionStore | None = None,
    audit: AuditRepository | None = None,
) -> ReviewGraph:
    """Build and compile the graph once; it can then run any number of reviews.

    With `fact_check`, the fact-check graph runs as a third parallel branch (ADR 0010).
    """
    grammar_agent = GrammarAgent(llm)
    style_agent = StyleAgent(llm)
    critic = FindingCritic(llm) if editorial else None

    async def grammar(state: ReviewState) -> ReviewUpdate:
        article = state["article"]
        response = await grammar_agent.review(article)
        if critic is not None:
            result, usage = await critic.filter(article, response, "grammar")
            return {"grammar_result": result, "usage": usage}
        return {"grammar_result": response.content, "usage": [response.usage]}

    async def style(state: ReviewState) -> ReviewUpdate:
        article = state["article"]
        if critic is not None and style_guide is not None:
            guided = await style_guide.review(article)
            result, usage = await critic.filter(article, guided, "style")
            return {"style_guide_result": result, "usage": usage}
        response = await style_agent.review(article)
        if critic is not None:
            result, usage = await critic.filter(article, response, "style")
            return {"style_result": result, "usage": usage}
        return {"style_result": response.content, "usage": [response.usage]}

    graph = StateGraph(ReviewState, input_schema=ReviewInput)
    if editorial:
        detector = InjectionDetector(llm)

        async def prepare_editorial(state: ReviewInput) -> ReviewUpdate:
            update = prepare_draft(state)
            warnings, usage = await detector.detect(update["article"])
            review_id = llm_call_context.get().review_id
            if warnings and audit is not None and review_id is not None:
                await audit.record(
                    "injection_detected",
                    actor="worker",
                    review_id=review_id,
                    version=state.get("review_version", 1),
                    details={"count": len(warnings)},
                )
            return {**update, "instruction_warnings": warnings, "usage": usage}

        graph.add_node("prepare_draft", prepare_editorial)
        editor = EditorInChief(llm)

        async def summarize(state: ReviewState) -> ReviewUpdate:
            brief = state.get("editorial_brief")
            if brief is None:
                raise RuntimeError("Editorial review finished without a to-do list.")
            result = await editor.summarize(brief, state["failed_sections"])
            return {"editorial_summary": result.content.summary, "usage": [result.usage]}

        async def group_findings(state: ReviewState) -> ReviewUpdate:
            """Set aside findings that match the owner's habits. No model is involved."""
            review_id = llm_call_context.get().review_id
            if revision_store is None or review_id is None:
                return {"grouped_findings": []}
            results = EditorialReviewResponse(
                grammar_result=state.get("grammar_result"),
                style_result=state.get("style_guide_result") or state.get("style_result"),
            )
            found = review_findings(state.get("original_draft", state["article"]), results)
            try:
                grouped = await revision_store.group_findings(
                    review_id, state.get("review_version", 1), found.values()
                )
            except Exception:
                # Memory is a convenience. Without it the editor sees every finding.
                logger.exception("Could not apply editor memory to review %s", review_id)
                grouped = ()
            return {"grouped_findings": sorted(grouped)}

        graph.add_node("group_findings", group_findings)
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
        graph.add_node("prepare_draft", prepare_draft)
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
        graph.add_edge(branches, "group_findings")
        graph.add_edge("group_findings", "editorial_brief")
        graph.add_edge("editorial_brief", "editor_in_chief")
        graph.add_edge("editor_in_chief", "merge_results")
    else:
        graph.add_edge(branches, "merge_results")
    if editorial:
        reviser = ReviseAgent(llm)

        async def set_aside_findings(state: ReviewState, config: RunnableConfig) -> Collection[str]:
            thread_id = config.get("configurable", {}).get("thread_id")
            if revision_store is None or not isinstance(thread_id, str):
                return ()
            return await revision_store.set_aside_findings(
                UUID(thread_id), state.get("review_version", 1)
            )

        async def revise(state: ReviewState, config: RunnableConfig) -> ReviewUpdate:
            draft = state.get("original_draft", state["article"])
            notes = state.get("revision_notes")
            targets = revision_targets(
                draft, state["response"], await set_aside_findings(state, config)
            )
            if notes is None or not targets:
                raise ValueError("Revision requires editor notes and flagged draft sentences.")
            context = llm_call_context.get()
            version = state.get("review_version", context.version) if context.review_id else None
            with call_context(version=version):
                result = await reviser.revise(draft, notes, targets)
            return {"revised_draft": result.content, "usage": [result.usage]}

        async def save_revision(state: ReviewState, config: RunnableConfig) -> ReviewUpdate:
            text = state.get("revised_draft")
            version = state.get("review_version", 1)
            if revision_store is None or text is None:
                raise RuntimeError("Revision is missing its draft or storage.")
            thread_id = config.get("configurable", {}).get("thread_id")
            if not isinstance(thread_id, str):
                raise RuntimeError("Revision requires a saved review thread.")
            review_id = UUID(thread_id)
            kept = kept_by_revision(
                state.get("original_draft", state["article"]),
                text,
                state["response"],
                await set_aside_findings(state, config),
            )
            await revision_store.save_revision(review_id, version, text, kept)
            return {
                "article": text,
                "original_draft": text,
                "review_version": version + 1,
                "grammar_result": None,
                "style_result": None,
                "style_guide_result": None,
                "fact_check_result": None,
                "editorial_brief": None,
                "editorial_summary": None,
                "grouped_findings": [],
                "decision_status": None,
                "revision_notes": None,
                "revised_draft": None,
                "failed_sections": Overwrite({}),
            }

        def after_decision(state: ReviewState) -> str:
            return "revise" if state.get("decision_status") == "revising" else END

        graph.add_node("await_editor", await_editor)
        graph.add_node("revise", revise, retry_policy=EDITORIAL_RETRY_POLICY)
        graph.add_node("save_revision", save_revision)
        graph.add_edge("merge_results", "await_editor")
        graph.add_conditional_edges("await_editor", after_decision, ["revise", END])
        graph.add_edge("revise", "save_revision")
        graph.add_edge("save_revision", "prepare_draft")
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
