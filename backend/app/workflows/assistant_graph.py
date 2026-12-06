"""Bounded read-tool loop and source validation for a saved-review question."""

import json
import re
from typing import NotRequired
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from pydantic import BaseModel, ValidationError
from typing_extensions import TypedDict

from app.agents.assistant import EditorAssistant
from app.core.tracing import graph_tracing
from app.llm.base import LLMError, Usage
from app.llm.tool_calls import (
    AssistantMessage,
    ToolCall,
    ToolDefinition,
    ToolMessage,
    ToolResultMessage,
    UserMessage,
)
from app.models.assistant import AssistantAnswer, AssistantExchange
from app.models.fact_check import Citation, ClaimResult, FactCheckResponse
from app.retrieval.corpus import Corpus
from app.tools.papers import GetPaperOutput
from app.tools.registry import ToolError, ToolRegistry
from app.tools.reviews import GetReviewOutput

MAX_TOOL_CALLS = 5
REVIEW_TOOLS = frozenset(
    {"get_review", "search_sources", "get_paper", "check_claims", "lookup_style_rule"}
)
_CITATION = re.compile(r"\[(?:(?P<label>[Ss][0-9]+)|(?P<doc>[\w.-]+):(?P<index>[^\[\]\s]+))\]")
_LIMIT_MESSAGE = "I reached the tool-call limit for this question."


class AssistantInput(TypedDict):
    review_id: UUID
    messages: list[ToolMessage]


class AssistantState(AssistantInput):
    tool_calls: NotRequired[int]
    tools_used: NotRequired[list[str]]
    usage: NotRequired[list[Usage]]
    response: NotRequired[AssistantAnswer]
    sources: NotRequired[dict[str, Citation]]
    saved_claims: NotRequired[list[ClaimResult]]
    review_context: NotRequired[str]
    disagreements: NotRequired[list[str]]


class AssistantOutput(TypedDict):
    response: AssistantAnswer


type AssistantGraph = CompiledStateGraph[AssistantState, None, AssistantInput, AssistantOutput]


def _source(corpus: Corpus | None, doc_id: str, index: int) -> Citation | None:
    document = corpus.get(doc_id) if corpus is not None else None
    if document is None or not 0 <= index < len(document.sentences):
        return None
    return Citation(
        doc_id=doc_id, title=document.title, sentence_index=index, text=document.sentences[index]
    )


def _tool_citations(result: BaseModel) -> list[Citation]:
    if isinstance(result, GetPaperOutput):
        return result.sentences
    facts = result if isinstance(result, FactCheckResponse) else None
    if isinstance(result, GetReviewOutput) and result.results is not None:
        facts = result.results.fact_check_result
    if facts is not None:
        return [citation for claim in facts.results for citation in claim.verdict.citations]
    return []


def _citation_labels(
    candidates: list[Citation], corpus: Corpus | None, sources: dict[str, Citation]
) -> dict[str, Citation]:
    known = {(source.doc_id, source.sentence_index): label for label, source in sources.items()}
    labels = {}
    for candidate in candidates:
        key = candidate.doc_id, candidate.sentence_index
        source = _source(corpus, *key)
        if source is None:
            continue
        label = known.get(key)
        if label is None:
            label = f"S{len(sources) + 1}"
            sources[label] = source
            known[key] = label
        labels[f"[{label}]"] = source
    return labels


def _claim_key(text: str) -> str:
    return " ".join(text.casefold().split()).rstrip(".!?")


def _disagreement_notes(saved: list[ClaimResult], fresh: FactCheckResponse) -> list[str]:
    saved_by_text = {_claim_key(item.claim.text): item.verdict.label for item in saved}
    notes = []
    for item in fresh.results:
        previous = saved_by_text.get(_claim_key(item.claim.text))
        current = item.verdict.label
        if previous is not None and previous != current:
            saved_label = previous.replace("_", " ")
            fresh_label = current.replace("_", " ")
            claim = _CITATION.sub("", item.claim.text)
            notes.append(
                f"For “{claim}” the saved review says {saved_label}, "
                f"but the fresh check says {fresh_label}."
            )
    return notes


def verify_citations(
    text: str, corpus: Corpus | None, sources: dict[str, Citation] | None = None
) -> tuple[str, list[Citation], int]:
    citations: dict[tuple[str, int], Citation] = {}
    removed = 0

    def verify(match: re.Match[str]) -> str:
        nonlocal removed
        label, doc_id, raw_index = match.groups()
        source = None
        if label:
            source = (sources or {}).get(label.upper())
        elif re.fullmatch(r"[0-9]{1,10}", raw_index):
            source = _source(corpus, doc_id, int(raw_index))
        if source is not None:
            citations[(source.doc_id, source.sentence_index)] = source
            return f"[{source.doc_id}:{source.sentence_index}]"
        removed += 1
        return ""

    answer = _CITATION.sub(verify, text).strip()
    if removed:
        answer = f"{answer}\n\nUnverifiable citations were removed.".strip()
    return answer, list(citations.values()), removed


def build_assistant_graph(
    assistant: EditorAssistant, registry: ToolRegistry, corpus: Corpus | None
) -> AssistantGraph:
    definitions = [
        ToolDefinition(
            name=tool.name,
            description=tool.description,
            input_schema=tool.input_model.model_json_schema(),
        )
        for tool in registry.list_tools()
        if tool.name in REVIEW_TOOLS
    ]
    allowed = {tool.name for tool in definitions}

    async def load_saved_findings(state: AssistantState) -> AssistantState:
        if "get_review" not in allowed:
            return state
        try:
            review = await registry.call("get_review", {"review_id": str(state["review_id"])})
        except ToolError:
            return state
        assert isinstance(review, GetReviewOutput)
        facts = review.results.fact_check_result if review.results is not None else None
        if facts is None:
            return state

        sources: dict[str, Citation] = {}
        findings = []
        for item in facts.results:
            labels = _citation_labels(item.verdict.citations, corpus, sources)
            findings.append(
                {
                    "claim": item.claim.text,
                    "verdict": item.verdict.label,
                    "explanation": item.verdict.explanation,
                    "evidence": {
                        label: source.model_dump(mode="json") for label, source in labels.items()
                    },
                }
            )
        return {
            **state,
            "saved_claims": facts.results,
            "review_context": json.dumps(findings),
            "sources": sources,
        }

    async def think(state: AssistantState) -> AssistantState:
        exhausted = state.get("tool_calls", 0) >= MAX_TOOL_CALLS
        # Keep schemas available for provider replay of earlier tool calls.
        result = await assistant.respond(
            state["review_id"],
            state["messages"],
            definitions,
            tool_budget_exhausted=exhausted,
            review_context=state.get("review_context"),
        )
        turn = result.content
        if exhausted and turn.tool_calls:
            turn = AssistantMessage(text=_LIMIT_MESSAGE)
        return {
            **state,
            "messages": [*state["messages"], turn],
            "usage": [*state.get("usage", []), result.usage],
        }

    async def execute(
        call: ToolCall,
        review_id: UUID,
        sources: dict[str, Citation],
        saved_claims: list[ClaimResult],
        disagreements: list[str],
    ) -> ToolResultMessage:
        try:
            if call.name not in allowed:
                raise ToolError("This tool is unavailable to the assistant.")
            arguments = call.arguments
            if call.name == "get_review" and arguments.get("review_id") != str(review_id):
                raise ToolError("The assistant can only access the open review.")
            result = await registry.call(call.name, arguments)
            payload = result.model_dump(mode="json")
            labels = _citation_labels(_tool_citations(result), corpus, sources)
            if labels:
                payload["citation_labels"] = {
                    label: source.model_dump(mode="json") for label, source in labels.items()
                }
            if call.name == "check_claims" and isinstance(result, FactCheckResponse):
                notes = _disagreement_notes(saved_claims, result)
                if notes:
                    payload["saved_review_disagreements"] = notes
                    disagreements.extend(notes)
            return ToolResultMessage(call_id=call.id, name=call.name, text=json.dumps(payload))
        except (ToolError, ValidationError, LLMError) as exc:
            message = (
                str(exc) if isinstance(exc, ToolError) else "The tool could not use that input."
            )
            return ToolResultMessage(call_id=call.id, name=call.name, text=message, is_error=True)

    async def run_tools(state: AssistantState) -> AssistantState:
        turn = state["messages"][-1]
        assert isinstance(turn, AssistantMessage)
        remaining = MAX_TOOL_CALLS - state.get("tool_calls", 0)
        accepted = turn.tool_calls[:remaining]
        sources = state.get("sources", {}).copy()
        disagreements = state.get("disagreements", []).copy()
        results = [
            await execute(
                call, state["review_id"], sources, state.get("saved_claims", []), disagreements
            )
            for call in accepted
        ]
        results.extend(
            ToolResultMessage(call_id=call.id, name=call.name, text=_LIMIT_MESSAGE, is_error=True)
            for call in turn.tool_calls[remaining:]
        )
        return {
            **state,
            "messages": [*state["messages"], *results],
            "sources": sources,
            "disagreements": disagreements,
            "tool_calls": state.get("tool_calls", 0) + len(accepted),
            "tools_used": [
                *state.get("tools_used", []),
                *(call.name for call in accepted if call.name in allowed),
            ],
        }

    def next_node(state: AssistantState) -> str:
        turn = state["messages"][-1]
        assert isinstance(turn, AssistantMessage)
        return "tools" if turn.tool_calls else "finalize"

    def finalize(state: AssistantState) -> AssistantState:
        turn = state["messages"][-1]
        assert isinstance(turn, AssistantMessage)
        answer, citations, removed = verify_citations(turn.text, corpus, state.get("sources"))
        for note in dict.fromkeys(state.get("disagreements", [])):
            if note.casefold() not in answer.casefold():
                answer = f"{answer}\n\n{note}".strip()
        return {
            **state,
            "response": AssistantAnswer(
                answer=answer,
                citations=citations,
                tools_used=state.get("tools_used", []),
                tool_calls=state.get("tool_calls", 0),
                usage=state.get("usage", []),
                removed_citations=removed,
            ),
        }

    graph = StateGraph(AssistantState, input_schema=AssistantInput, output_schema=AssistantOutput)
    graph.add_node("load_saved_findings", load_saved_findings)
    graph.add_node("assistant", think)
    graph.add_node("tools", run_tools)
    graph.add_node("finalize", finalize)
    graph.add_edge(START, "load_saved_findings")
    graph.add_edge("load_saved_findings", "assistant")
    graph.add_conditional_edges("assistant", next_node, ["tools", "finalize"])
    graph.add_edge("tools", "assistant")
    graph.add_edge("finalize", END)
    return graph.compile()


async def ask_assistant(
    graph: AssistantGraph, review_id: UUID, question: str, history: list[AssistantExchange]
) -> AssistantAnswer:
    messages: list[ToolMessage] = []
    for exchange in history:
        messages.extend(
            [UserMessage(text=exchange.question), AssistantMessage(text=exchange.response.answer)]
        )
    messages.append(UserMessage(text=question))
    with graph_tracing():
        output = await graph.ainvoke({"review_id": review_id, "messages": messages})
    return output["response"]
