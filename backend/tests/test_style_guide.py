import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.agents.style_guide import StyleGuideAgent, StyleGuideAnswer, load_style_guide
from app.models.review import EditorialReviewResponse
from app.retrieval.bm25 import BM25Retriever
from app.retrieval.rerank import RerankingRetriever
from app.workflows.review_graph import build_review_graph
from evals.core.datasets import load_style_guide_cases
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

    assert result["metrics"] == {"precision": 1.0, "recall": 0.5}
    assert result["reported_rule_ids"] == 1
    assert result["matched_rule_ids"] == 1


@pytest.mark.parametrize(
    ("rule_id", "matching", "unrelated"),
    [
        ("STYLE-001", "the FDA", "the agency"),
        ("STYLE-002", "25%", "25 percent"),
        ("STYLE-015", "03/04/26", "March 4, 2026"),
        ("STYLE-017", "3 kg and 8 pounds", "13"),
        ("STYLE-034", "A VERY warm day", "A very warm day"),
    ],
)
def test_house_rule_patterns_apply_to_the_quoted_passage(
    rule_id: str, matching: str, unrelated: str
) -> None:
    guide = load_style_guide()
    assert guide.applies_to(rule_id, matching)
    assert not guide.applies_to(rule_id, unrelated)


async def test_saved_style_checks_the_quote_even_if_the_pattern_matches_elsewhere() -> None:
    article = "A VERY warm day. The weather was pleasant."
    issue = {
        "rule_id": "STYLE-034",
        "type": "house style",
        "text": "The weather was pleasant.",
        "issue": "Avoid capital letters for emphasis.",
        "suggestion": "The weather was nice.",
    }
    llm = FakeLLM(
        [
            {
                "score": 80,
                "summary": "Change the emphasis.",
                "issues": [
                    issue,
                    {**issue, "text": "VERY", "suggestion": " very "},
                    {**issue, "text": "VERY warm", "suggestion": "warm"},
                ],
            }
        ]
    )
    guide = load_style_guide()
    agent = StyleGuideAgent(llm, BM25Retriever(guide), guide)

    result = await agent.review(article)

    assert "STYLE-034" in llm.calls[0].prompt
    assert [item.text for item in result.content.issues] == ["VERY warm"]
