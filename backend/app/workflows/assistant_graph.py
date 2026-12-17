"""Bounded read-tool loop and source validation for a saved-review question."""

import json
import re
from typing import NotRequired
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.runtime import Runtime
from langsmith import tracing_context
from pydantic import BaseModel, ValidationError
from typing_extensions import TypedDict

from app.agents.assistant import EditorAssistant
from app.connectors.client import ConnectorPermissionError
from app.connectors.reads import MAX_RESULT_CHARS, ConnectorAccess, ProposableTool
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
from app.memory.context import SUGGEST, MemorySource, Preferences, valid_quote
from app.models.assistant import AssistantAnswer, AssistantExchange, OutsideReference
from app.models.connector_actions import ProposalDraft, canonical_arguments
from app.models.fact_check import Citation, ClaimResult, FactCheckResponse
from app.retrieval.corpus import Corpus
from app.security.limits import LimitHit
from app.security.untrusted import strip_boundaries, untrusted
from app.tools.papers import GetPaperOutput
from app.tools.registry import ToolError, ToolRegistry
from app.tools.reviews import GetReviewOutput

MAX_TOOL_CALLS = 5
MAX_CONNECTED_TOOL_CALLS = 6
MAX_OUTSIDE_CALLS = 3
REVIEW_TOOLS = frozenset(
    {"get_review", "search_sources", "get_paper", "check_claims", "lookup_style_rule"}
)
_CITATION = re.compile(r"\[(?:(?P<label>[Ss][0-9]+)|(?P<doc>[\w.-]+):(?P<index>[^\[\]\s]+))\]")
_OUTSIDE_LABEL = re.compile(r"\[(A[0-9]+)\]", re.IGNORECASE)
_OUTSIDE_LIMIT = "I reached the connected-app request limit for this question."
_LIMIT_MESSAGE = "I reached the tool-call limit for this question."


class AssistantInput(TypedDict):
    memory: NotRequired[MemorySource | None]
    review_id: UUID
    messages: list[ToolMessage]


class AssistantState(AssistantInput):
    preferences: NotRequired[Preferences]
    suggestion: NotRequired[str | None]
    tool_calls: NotRequired[int]
    tools_used: NotRequired[list[str]]
    usage: NotRequired[list[Usage]]
    response: NotRequired[AssistantAnswer]
    sources: NotRequired[dict[str, Citation]]
    saved_claims: NotRequired[list[ClaimResult]]
    review_context: NotRequired[str]
    disagreements: NotRequired[list[str]]
    outside_calls: NotRequired[int]
    outside_apps: NotRequired[list[str]]
    outside_refs: NotRequired[dict[str, OutsideReference]]
    outside_warnings: NotRequired[list[str]]
    outside_denied: NotRequired[list[str]]
    proposal_drafts: NotRequired[list[ProposalDraft]]
    read_draft: NotRequired[bool]


class AssistantOutput(TypedDict):
    response: AssistantAnswer


type AssistantGraph = CompiledStateGraph[
    AssistantState, ConnectorAccess, AssistantInput, AssistantOutput
]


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
    text: str,
    corpus: Corpus | None,
    sources: dict[str, Citation] | None = None,
    *,
    require_seen: bool = False,
) -> tuple[str, list[Citation], int]:
    citations: dict[tuple[str, int], Citation] = {}
    removed = 0
    seen = {(item.doc_id, item.sentence_index) for item in (sources or {}).values()}

    def verify(match: re.Match[str]) -> str:
        nonlocal removed
        label, doc_id, raw_index = match.groups()
        source = None
        if label:
            source = (sources or {}).get(label.upper())
        elif re.fullmatch(r"[0-9]{1,10}", raw_index):
            key = (doc_id, int(raw_index))
            if not require_seen or key in seen:
                source = _source(corpus, *key)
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
        memory = state.get("memory")
        question = state["messages"][-1]
        if memory and isinstance(question, UserMessage):
            state["preferences"] = await memory.prepare(review, question.text)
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

    async def think(state: AssistantState, runtime: Runtime[ConnectorAccess]) -> AssistantState:
        # When the whole message is the proposed preference, there is no review
        # question to answer. A second model call can invent one from the findings.
        prefs = state.get("preferences")
        suggestion = state.get("suggestion")
        if (
            prefs
            and suggestion
            and state.get("tool_calls") == 1
            and prefs.question.rstrip(".!") == suggestion.rstrip(".!")
        ):
            confirmation = AssistantMessage(
                text="Choose Remember to use this preference in future reviews."
            )
            return {**state, "messages": [*state["messages"], confirmation]}

        access = runtime.context
        exhausted = state.get("tool_calls", 0) >= _budget(access)
        outside = (
            []
            if access is None
            else [
                *(tool.definition for tool in access.tools.values()),
                *(tool.definition for tool in access.proposals.values()),
            ]
        )
        # Keep schemas available for provider replay of earlier tool calls.
        if prefs:
            outside.append(SUGGEST)
        result = await assistant.respond(
            state["review_id"],
            state["messages"],
            [*definitions, *outside],
            preferences=prefs.block if prefs else None,
            tool_budget_exhausted=exhausted,
            outside_budget_exhausted=state.get("outside_calls", 0) >= MAX_OUTSIDE_CALLS,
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

    async def run_tools(state: AssistantState, runtime: Runtime[ConnectorAccess]) -> AssistantState:
        turn = state["messages"][-1]
        assert isinstance(turn, AssistantMessage)
        access = runtime.context
        outside = {} if access is None else access.tools
        proposable = {} if access is None else access.proposals
        remaining = _budget(access) - state.get("tool_calls", 0)
        accepted = turn.tool_calls[:remaining]
        sources = state.get("sources", {}).copy()
        disagreements = state.get("disagreements", []).copy()
        outside_refs = state.get("outside_refs", {}).copy()
        outside_apps = state.get("outside_apps", []).copy()
        warnings = state.get("outside_warnings", []).copy()
        denied = state.get("outside_denied", []).copy()
        proposals = state.get("proposal_drafts", []).copy()
        read_draft = state.get("read_draft", False)
        outside_calls = state.get("outside_calls", 0)
        usage = state.get("usage", []).copy()
        tools_used = state.get("tools_used", []).copy()
        results = []
        suggestion = state.get("suggestion")
        prefs = state.get("preferences")
        for call in accepted:
            if prefs and call.name == SUGGEST.name:
                quote = call.arguments.get("quote")
                if suggestion is None and valid_quote(quote, prefs.question, prefs.excluded):
                    suggestion = quote
                    proposed = True
                else:
                    proposed = False
                results.append(
                    ToolResultMessage(
                        call_id=call.id,
                        name=call.name,
                        text="Card proposed. Nothing saved." if proposed else "No card proposed.",
                        is_error=not proposed,
                    )
                )
                tools_used.append(call.name)
                continue
            tool = outside.get(call.name)
            proposal = proposable.get(call.name)
            if tool is None and proposal is None:
                result_message = await execute(
                    call, state["review_id"], sources, state.get("saved_claims", []), disagreements
                )
                results.append(result_message)
                if call.name in allowed:
                    tools_used.append(call.name)
                if call.name == "get_review" and not result_message.is_error:
                    read_draft = True
                continue
            if outside_calls >= MAX_OUTSIDE_CALLS:
                results.append(
                    ToolResultMessage(
                        call_id=call.id, name=call.name, text=_OUTSIDE_LIMIT, is_error=True
                    )
                )
                continue
            outside_calls += 1
            if proposal is not None:
                results.append(_make_proposal(call, proposal, proposals))
                continue
            assert tool is not None
            try:
                result = await tool.call(call.arguments)
            except LimitHit as hit:
                results.append(
                    ToolResultMessage(
                        call_id=call.id,
                        name=call.name,
                        text=hit.message,
                        is_error=True,
                    )
                )
                continue
            except ConnectorPermissionError as exc:
                denied.append(tool.app)
                results.append(
                    ToolResultMessage(call_id=call.id, name=call.name, text=str(exc), is_error=True)
                )
                continue
            except Exception:
                # Outside SDK failures may include response text or credential material.
                results.append(
                    ToolResultMessage(
                        call_id=call.id,
                        name=call.name,
                        text="The connected app read was unavailable. Check its tools in Settings.",
                        is_error=True,
                    )
                )
                continue
            tools_used.append(call.name)
            outside_apps.append(tool.app)
            usage.extend(result.usage)
            if result.warning:
                warnings.append(tool.app)
            labels = {}
            for item in result.sources:
                existing = next(
                    (
                        ref
                        for ref in outside_refs.values()
                        if (ref.app, ref.url) == (item.app, item.url)
                    ),
                    None,
                )
                if existing is None:
                    label = f"A{len(outside_refs) + 1}"
                    existing = OutsideReference(label=label, **item.model_dump())
                    outside_refs[label] = existing
                labels[f"[{existing.label}]"] = _strip_source_markers(existing.title)
            header = f"Connected app data from {tool.app}. Item labels: {json.dumps(labels)}"
            data = _strip_source_markers(result.text)
            text = f"{header}\n{data}"[:MAX_RESULT_CHARS]
            results.append(ToolResultMessage(call_id=call.id, name=call.name, text=text))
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
            "tools_used": tools_used,
            "outside_calls": outside_calls,
            "outside_apps": outside_apps,
            "outside_refs": outside_refs,
            "outside_warnings": warnings,
            "outside_denied": denied,
            "suggestion": suggestion,
            "proposal_drafts": proposals,
            "read_draft": read_draft,
            "usage": usage,
        }

    def next_node(state: AssistantState) -> str:
        turn = state["messages"][-1]
        assert isinstance(turn, AssistantMessage)
        return "tools" if turn.tool_calls else "finalize"

    def finalize(state: AssistantState, runtime: Runtime[ConnectorAccess]) -> AssistantState:
        turn = state["messages"][-1]
        assert isinstance(turn, AssistantMessage)
        apps = list(dict.fromkeys(state.get("outside_apps", [])))
        refs = state.get("outside_refs", {})
        selected: dict[str, OutsideReference] = {}

        def verify_outside(match: re.Match[str]) -> str:
            label = match[1].upper()
            if reference := refs.get(label):
                selected[label] = reference
                return f"[{label}]"
            return ""

        exposed = runtime.context is not None and bool(
            runtime.context.tools or runtime.context.proposals
        )
        text = strip_boundaries(turn.text)
        if exposed:
            text = _OUTSIDE_LABEL.sub(verify_outside, text)
        answer, citations, removed = verify_citations(
            text, corpus, state.get("sources"), require_seen=exposed
        )
        if apps:
            answer = f"{answer}\n\nConnected apps consulted: {', '.join(apps)}.".strip()
        for app in dict.fromkeys(state.get("outside_denied", [])):
            # State the cause ourselves: a model may describe it as a connection problem.
            answer = (
                f"{answer}\n\n{app} refused a request because its sign-in lacks a required "
                "permission. Check the connection in Settings."
            ).strip()
        for note in dict.fromkeys(state.get("disagreements", [])):
            if note.casefold() not in answer.casefold():
                answer = f"{answer}\n\n{note}".strip()
        return {
            **state,
            "response": AssistantAnswer(
                suggestion=state.get("suggestion"),
                memory_note=state["preferences"].note if "preferences" in state else "",
                answer=answer,
                citations=citations,
                tools_used=state.get("tools_used", []),
                tool_calls=state.get("tool_calls", 0),
                usage=state.get("usage", []),
                removed_citations=removed,
                outside_references=list((selected or refs).values()),
                outside_apps=apps,
                outside_context=exposed,
                outside_instruction_warnings=list(dict.fromkeys(state.get("outside_warnings", []))),
                proposal_drafts=[
                    draft.model_copy(
                        update={"read_private_content": bool(apps or state.get("read_draft"))}
                    )
                    for draft in state.get("proposal_drafts", [])
                ],
            ),
        }

    graph = StateGraph(
        AssistantState,
        context_schema=ConnectorAccess,
        input_schema=AssistantInput,
        output_schema=AssistantOutput,
    )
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


def _make_proposal(
    call: ToolCall, proposal: ProposableTool, proposals: list[ProposalDraft]
) -> ToolResultMessage:
    try:
        arguments = canonical_arguments(call.arguments)
    except ValueError:
        return ToolResultMessage(
            call_id=call.id,
            name=call.name,
            text="These arguments could not be shown in full for approval.",
            is_error=True,
        )
    proposals.append(
        ProposalDraft(
            owner=proposal.owner,
            connection_id=proposal.tool.connection_id,
            app=proposal.app,
            tool=proposal.tool.remote_name,
            fingerprint=proposal.tool.fingerprint,
            read_only_hint=proposal.tool.read_only_hint,
            arguments_json=arguments,
        )
    )
    return ToolResultMessage(
        call_id=call.id,
        name=call.name,
        text="A proposed action is ready for the editor to review. It has not run.",
    )


def _budget(access: ConnectorAccess | None) -> int:
    return MAX_CONNECTED_TOOL_CALLS if access is not None and access.connected else MAX_TOOL_CALLS


def _strip_source_markers(text: str) -> str:
    return _OUTSIDE_LABEL.sub("", _CITATION.sub("", text))


async def ask_assistant(
    graph: AssistantGraph,
    review_id: UUID,
    question: str,
    history: list[AssistantExchange],
    *,
    memory: MemorySource | None = None,
    connector_access: ConnectorAccess | None = None,
) -> AssistantAnswer:
    messages: list[ToolMessage] = []
    for exchange in history:
        # Answers saved before boundary stripping can still contain copied tags.
        previous = strip_boundaries(exchange.response.answer)
        if exchange.response.outside_context or exchange.response.outside_apps:
            previous = untrusted(_OUTSIDE_LABEL.sub("", previous))
        messages.extend([UserMessage(text=exchange.question), AssistantMessage(text=previous)])
    messages.append(UserMessage(text=question))
    private = (
        connector_access is not None
        and connector_access.connected
        or any(
            exchange.response.outside_context or exchange.response.outside_apps
            for exchange in history
        )
    )
    with tracing_context(enabled=False) if private or memory else graph_tracing():
        output = await graph.ainvoke(
            {"review_id": review_id, "messages": messages, "memory": memory},
            context=connector_access,
        )
    return output["response"]
