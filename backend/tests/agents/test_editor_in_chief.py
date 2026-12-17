import json

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from app.agents.editor_in_chief import EditorSummary
from app.agents.style_guide import StyleGuideAnswer
from app.llm.base import LLMTransientError
from app.models.fact_check import Claim, ClaimResult, FactCheckResponse, Label, Verdict
from app.models.review import EditorialReviewResponse
from app.workflows.fact_check_state import FactCheckInput, FactCheckState, FactCheckUpdate
from app.workflows.review_graph import build_review_graph
from tests.support.api import by_agent
from tests.support.fakes import FakeAnswer, FakeCall, FakeLLM, prompt_data
from tests.support.style_guide import ARTICLE, PERCENT_ISSUE, agent_for


def claim_result(claim_id: str, label: Label, needs_review: bool) -> ClaimResult:
    return ClaimResult(
        claim=Claim(id=claim_id, text=claim_id, source_sentence=claim_id),
        verdict=Verdict(label=label, explanation="The evidence was checked."),
        needs_review=needs_review,
    )


@pytest.mark.parametrize("summary_fails", [False, True])
async def test_saved_review_builds_its_own_counts_and_keeps_them_if_summary_fails(
    summary_fails: bool,
) -> None:
    claims = [
        claim_result("wrong", "contradicted", False),
        claim_result("unclear", "not_enough_info", True),
        claim_result("correct", "supported", False),
    ]

    def fact_check(state: FactCheckState) -> FactCheckUpdate:
        return {"response": FactCheckResponse(results=claims), "usage": []}

    graph = StateGraph(FactCheckState, input_schema=FactCheckInput)
    graph.add_node("check", fact_check)
    graph.add_edge(START, "check")
    graph.add_edge("check", END)

    async def respond(call: FakeCall) -> FakeAnswer:
        if call.schema is StyleGuideAnswer:
            return {"score": 90, "summary": "Edit.", "issues": [PERCENT_ISSUE]}
        if call.schema is EditorSummary:
            findings = json.loads(prompt_data(call.prompt).split("\n", 1)[1])
            assert findings["brief"]["counts"] == {
                "contradicted_claims": 1,
                "claims_needing_review": 1,
                "style_violations": 1,
            }
            if summary_fails:
                raise LLMTransientError("summary timed out")
            return {"summary": "Check the flagged claims and the percentage wording."}
        return await by_agent(call)

    llm = FakeLLM(responder=respond)
    review = build_review_graph(
        llm,
        graph.compile(),
        checkpointer=InMemorySaver(),
        editorial=True,
        style_guide=agent_for(llm),
    )
    final = await review.ainvoke({"article": ARTICLE}, {"configurable": {"thread_id": "editor"}})
    response = final["response"]

    assert isinstance(response, EditorialReviewResponse)
    assert response.brief is not None
    assert response.brief.model_dump() == {
        "counts": {"contradicted_claims": 1, "claims_needing_review": 1, "style_violations": 1},
        "items": [
            {
                "kind": "claim",
                "claim_id": "wrong",
                "text": "wrong",
                "contradicted": True,
                "needs_review": False,
            },
            {
                "kind": "claim",
                "claim_id": "unclear",
                "text": "unclear",
                "contradicted": False,
                "needs_review": True,
            },
            {"kind": "style", "issue_index": 0, "rule_id": "STYLE-002", "text": "25%"},
        ],
    }
    assert response.grammar_result is not None
    assert response.style_result is not None
    assert response.fact_check_result is not None
    assert len([call for call in llm.calls if call.schema is EditorSummary]) == (
        3 if summary_fails else 1
    )
    if summary_fails:
        assert response.summary is None
        assert set(response.failed_sections) == {"editor_in_chief"}
    else:
        assert response.summary == "Check the flagged claims and the percentage wording."
        assert not response.failed_sections
