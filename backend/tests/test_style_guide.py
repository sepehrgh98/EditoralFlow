from langgraph.checkpoint.memory import InMemorySaver

from app.agents.style_guide import StyleGuideAgent, StyleGuideAnswer, load_style_guide
from app.models.review import EditorialReviewResponse
from app.retrieval.bm25 import BM25Retriever
from app.retrieval.rerank import RerankingRetriever
from app.workflows.review_graph import build_review_graph
from evals.datasets import load_style_guide_cases
from evals.runners.style_guide import evaluate_style_guide
from tests.conftest import EqualScoreReranker
from tests.fakes import FakeAnswer, FakeCall, FakeLLM
from tests.test_api import by_agent

ARTICLE = "Of the 200 respondents, 25% said they would return."
PERCENT_ISSUE = {
    "rule_id": "STYLE-002",
    "type": "house style",
    "text": "25%",
    "issue": "Use the word percent.",
    "suggestion": "25 percent",
}


def agent_for(llm: FakeLLM) -> StyleGuideAgent:
    guide = load_style_guide()
    return StyleGuideAgent(
        llm, RerankingRetriever(BM25Retriever(guide), EqualScoreReranker()), guide
    )


async def test_saved_style_cites_exact_rules_and_drops_unsupplied_rule_ids() -> None:
    guide = load_style_guide()
    rule = guide.get("STYLE-002")
    assert rule is not None and len(list(guide)) == 40

    async def respond(call: FakeCall) -> FakeAnswer:
        if call.schema is not StyleGuideAnswer:
            return await by_agent(call)
        assert "STYLE-002" in call.prompt
        assert "STYLE-038" not in call.prompt  # Real rule, but not retrieved for this draft.
        return {
            "score": 90,
            "summary": "Check the percentage.",
            "issues": [
                PERCENT_ISSUE,
                {**PERCENT_ISSUE, "rule_id": "STYLE-999"},
                {**PERCENT_ISSUE, "rule_id": "STYLE-038"},
                {**PERCENT_ISSUE, "text": "30%"},
            ],
        }

    llm = FakeLLM(responder=respond)
    graph = build_review_graph(
        llm, checkpointer=InMemorySaver(), editorial=True, style_guide=agent_for(llm)
    )
    result = await graph.ainvoke({"article": ARTICLE}, {"configurable": {"thread_id": "style"}})
    response = result["response"]
    assert isinstance(response, EditorialReviewResponse)
    assert response.style_result is not None
    [issue] = response.style_result.model_dump()["issues"]
    assert issue["rule"] == {"rule_id": rule.doc_id, "title": rule.title, "text": rule.text}
    assert issue["text"] == "25%"
    assert not response.failed_sections


async def test_style_eval_scores_planted_rules_and_clean_controls() -> None:
    cases = load_style_guide_cases()
    guide = load_style_guide()
    assert len({case.id for case in cases}) == len(cases)
    assert all(guide.get(case.rule_id) is not None for case in cases if case.rule_id is not None)

    llm = FakeLLM(
        [
            {"score": 90, "summary": "Edit.", "issues": [PERCENT_ISSUE, PERCENT_ISSUE]},
            {"score": 95, "summary": "Edit.", "issues": [{**PERCENT_ISSUE, "text": "percent"}]},
            {"score": 100, "summary": "Clean.", "issues": []},
        ]
    )
    result = await evaluate_style_guide(agent_for(llm), cases[:3])

    assert result["metrics"] == {"precision": 0.5, "recall": 0.5}
    assert result["reported_rule_ids"] == 2
    assert result["matched_rule_ids"] == 1
