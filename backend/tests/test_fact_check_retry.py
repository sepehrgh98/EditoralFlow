import pytest

from app.agents.context import ContextAssembler
from app.agents.critic import CriticAnswer
from app.agents.query_rewriter import QueryRewriter, RewriteAnswer
from app.agents.verifier import VerifierAnswer
from app.llm.base import LLMOutputError
from app.models.fact_check import Claim
from app.retrieval.base import Passage, Retriever
from app.retrieval.corpus import Document
from app.workflows.fact_check_graph import build_fact_check_graph, run_fact_check
from tests.fakes import FakeAnswer, FakeLLM, FakeReranker

CLAIM = "The treatment reduces symptoms in children."
QUERIES = ["pediatric trial symptom reduction", "therapy outcomes in children"]
EXTRACT = {"claims": [{"text": CLAIM, "source_sentence": CLAIM}]}
SUPPORT = {
    "label": "supported",
    "sentence_numbers": [1],
    "explanation": "The trial found an effect.",
    "confidence": 0.85,
}
ABSTAIN = {
    "label": "not_enough_info",
    "sentence_numbers": [],
    "explanation": "The cited evidence does not settle the claim.",
    "confidence": 0.9,
}
ACCEPT = {"holds": True, "reason": "The cited trial supports the claim."}
REJECT = {"holds": False, "reason": "The evidence does not establish the claim."}
REWRITE = {"queries": QUERIES}
ADULTS = "Adults had fewer symptoms in the trial."
CHILDREN = "Treated children had fewer symptoms."
OFF_TOPIC = "Researchers surveyed bird migration."


def paper(doc_id: str, sentence: str) -> Passage:
    return Passage(document=Document(doc_id=doc_id, title=doc_id, sentences=[sentence]), score=1)


class ScriptedRetriever(Retriever):
    def __init__(self, rankings: dict[str, list[Passage]]) -> None:
        self.rankings = rankings
        self.calls: list[str] = []

    async def search(self, query: str, k: int = 3) -> list[Passage]:
        self.calls.append(query)
        return self.rankings[query][:k]


@pytest.mark.parametrize(
    ("second_critique", "needs_review"),
    [(ACCEPT, False), (REJECT, True)],
)
async def test_rejected_proof_retries_with_fused_search_results(
    second_critique: FakeAnswer, needs_review: bool
) -> None:
    adults = paper("adults", ADULTS)
    children = paper("children", CHILDREN)
    off_topic = paper("birds", OFF_TOPIC)
    retriever = ScriptedRetriever(
        {CLAIM: [adults], QUERIES[0]: [off_topic, children], QUERIES[1]: [children]}
    )
    scorer = FakeReranker({(CLAIM, text): 1.0 for text in (ADULTS, CHILDREN, OFF_TOPIC)})
    llm = FakeLLM([EXTRACT, SUPPORT, REJECT, REWRITE, SUPPORT, second_critique])
    graph = build_fact_check_graph(llm, retriever, context_assembler=ContextAssembler(scorer, 4096))

    response, usage = await run_fact_check(graph, CLAIM)

    [result] = response.results
    assert result.retries == 1
    assert result.needs_review is needs_review
    assert result.retrieved_doc_ids == ["children", "adults", "birds"]
    assert retriever.calls[0] == CLAIM
    assert sorted(retriever.calls[1:]) == sorted(QUERIES)
    assert len(usage) == 6
    assert [call.schema for call in llm.calls[1:]] == [
        VerifierAnswer,
        CriticAnswer,
        RewriteAnswer,
        VerifierAnswer,
        CriticAnswer,
    ]
    assert llm.calls[3].tier == "fast"
    assert llm.calls[4].prompt.startswith(f"Claim:\n{CLAIM}\n")
    if needs_review:
        assert result.verdict.label == "not_enough_info"
        assert result.verdict.citations == []
        assert result.verdict.explanation == REJECT["reason"]
    else:
        assert result.verdict.label == "supported"
        [citation] = result.verdict.citations
        assert (citation.doc_id, citation.sentence_index, citation.text) == (
            "children",
            0,
            CHILDREN,
        )


@pytest.mark.parametrize("score", [None, -0.1, 0.0])
async def test_abstention_retries_only_for_missing_or_off_topic_evidence(
    score: float | None,
) -> None:
    passages = [] if score is None else [paper("birds", OFF_TOPIC)]
    retriever = ScriptedRetriever({CLAIM: passages, **dict.fromkeys(QUERIES, [])})
    scorer = FakeReranker({(CLAIM, OFF_TOPIC): score} if score is not None else {})
    script: list[FakeAnswer] = [EXTRACT]
    if score is None:
        script += [REWRITE]
    elif score < 0:
        script += [ABSTAIN, REWRITE, ABSTAIN]
    else:
        script += [ABSTAIN]
    llm = FakeLLM(script)
    graph = build_fact_check_graph(llm, retriever, context_assembler=ContextAssembler(scorer, 4096))

    response, usage = await run_fact_check(graph, CLAIM)

    [result] = response.results
    should_retry = score is None or score < 0
    assert result.retries == int(should_retry)
    assert result.needs_review is should_retry
    assert result.verdict.label == "not_enough_info"
    assert result.verdict.citations == []
    assert all(call.schema is not CriticAnswer for call in llm.calls)
    expected_queries = QUERIES if should_retry else []
    assert sorted(retriever.calls[1:]) == sorted(expected_queries)
    assert len(usage) == len(script) == len(llm.calls)


@pytest.mark.parametrize("threshold", [None, 0.85, 0.86])
async def test_confidence_gate_runs_after_good_proof_without_retry(threshold: float | None) -> None:
    retriever = ScriptedRetriever({CLAIM: [paper("children", CHILDREN)]})
    llm = FakeLLM([EXTRACT, SUPPORT, ACCEPT])
    graph = build_fact_check_graph(llm, retriever, confidence_threshold=threshold)

    response, _ = await run_fact_check(graph, CLAIM)

    [result] = response.results
    flagged = threshold == 0.86
    assert result.retries == 0
    assert result.needs_review is flagged
    assert result.verdict.label == ("not_enough_info" if flagged else "supported")
    assert bool(result.verdict.citations) is not flagged
    assert result.confidence == 0.85
    assert retriever.calls == [CLAIM]


@pytest.mark.parametrize("queries", [[""], [" ", "valid"], ["Same", " same "], [CLAIM, "other"]])
async def test_query_rewriter_rejects_invalid_alternatives(queries: list[str]) -> None:
    llm = FakeLLM([{"queries": queries}])
    claim = Claim(id="c1", text=CLAIM, source_sentence=CLAIM)

    with pytest.raises(LLMOutputError):
        await QueryRewriter(llm).rewrite(claim)
