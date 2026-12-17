"""Saved-review finding checks, with the same scripted interface as the agents."""

import json

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.agents.editor_in_chief import EditorSummary
from app.agents.finding_critic import FindingCriticAnswer
from app.agents.style_guide import StyleGuideAnswer
from app.llm.base import LLMTransientError
from app.models.review import AgentResult, EditorialReviewResponse
from app.workflows.review_graph import build_review_graph
from tests.support.fakes import FakeAnswer, FakeCall, FakeLLM, prompt_data
from tests.support.style_guide import PERCENT_ISSUE, agent_for

ARTICLE = (
    "The findings was surprising. They agreed on the plan. Of the 200 respondents, 25% returned."
)
GRAMMAR_ERROR = {
    "type": "agreement",
    "text": "findings was",
    "issue": "The subject is plural.",
    "suggestion": "findings were",
}
FALSE_GRAMMAR = {
    "type": "preposition",
    "text": "agreed on the plan",
    "issue": "The phrase needs another preposition even though it is correct as written.",
    "suggestion": "agreed upon the plan",
}
FALSE_STYLE = {
    **PERCENT_ISSUE,
    "issue": "A percent sign is unsuitable even though using it here is correct.",
    "suggestion": "one quarter",
}


@pytest.mark.parametrize("critic_fails", [False, True])
async def test_saved_review_filters_each_section_in_one_call(critic_fails: bool) -> None:
    seen: dict[str, list[dict[str, object]]] = {}

    async def respond(call: FakeCall) -> FakeAnswer:
        if call.schema is AgentResult:
            issues = [GRAMMAR_ERROR, FALSE_GRAMMAR, {**GRAMMAR_ERROR, "text": "invented quote"}]
            return {"score": 80, "issues": issues, "summary": "Review the grammar."}
        if call.schema is StyleGuideAnswer:
            return {"score": 90, "issues": [PERCENT_ISSUE, FALSE_STYLE], "summary": "Edit."}
        if call.schema is FindingCriticAnswer:
            header, payload = prompt_data(call.prompt).split("\n", 1)
            section = header.removeprefix("Section: ")
            assert section not in seen
            seen[section] = json.loads(payload.split("\n", 2)[-1])
            assert call.tier == "fast"
            if critic_fails and section == "grammar":
                raise LLMTransientError("Critic unavailable.")
            return {"rejected_findings": [2, 2, 99]}
        assert call.schema is EditorSummary
        return {"summary": "Review the remaining findings."}

    llm = FakeLLM(responder=respond)
    graph = build_review_graph(
        llm, checkpointer=InMemorySaver(), editorial=True, style_guide=agent_for(llm)
    )
    final = await graph.ainvoke({"article": ARTICLE}, {"configurable": {"thread_id": "critic"}})
    result = final["response"]

    assert isinstance(result, EditorialReviewResponse)
    assert not result.failed_sections
    assert result.grammar_result is not None and result.style_result is not None
    expected_grammar = [GRAMMAR_ERROR, FALSE_GRAMMAR] if critic_fails else [GRAMMAR_ERROR]
    assert [issue.model_dump() for issue in result.grammar_result.issues] == expected_grammar
    [style_issue] = result.style_result.issues
    assert style_issue.suggestion == PERCENT_ISSUE["suggestion"]
    assert result.brief is not None and result.brief.counts.style_violations == 1
    assert [item["sentences"] for item in seen["grammar"]] == [
        ["The findings was surprising."],
        ["They agreed on the plan."],
    ]
    assert len(seen["style"]) == 2
    rule = seen["style"][0]["rule"]
    assert isinstance(rule, dict) and rule["rule_id"] == "STYLE-002"
    assert len(llm.calls) == 5
    assert len(final["usage"]) == (4 if critic_fails else 5)


async def test_saved_review_skips_critic_when_no_findings_survive_code_checks() -> None:
    async def respond(call: FakeCall) -> FakeAnswer:
        if call.schema is EditorSummary:
            return {"summary": "No remaining findings."}
        assert call.schema is AgentResult
        return {
            "score": 90,
            "issues": [{**GRAMMAR_ERROR, "text": "invented quote"}],
            "summary": "Review.",
        }

    llm = FakeLLM(responder=respond)
    graph = build_review_graph(llm, checkpointer=InMemorySaver(), editorial=True)
    final = await graph.ainvoke({"article": ARTICLE}, {"configurable": {"thread_id": "empty"}})

    result = final["response"]
    assert isinstance(result, EditorialReviewResponse)
    assert result.grammar_result is not None and result.style_result is not None
    assert not result.grammar_result.issues and not result.style_result.issues
    assert [call.schema for call in llm.calls] == [AgentResult, AgentResult, EditorSummary]
