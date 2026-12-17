"""Check escalation with the real claim graph and scripted model answers."""

import pytest

from app.agents.verifier import VerifierAnswer
from app.cache.verdicts import VerdictCache
from app.workflows.fact_check_graph import build_claim_graph
from app.workflows.fact_check_state import ClaimInput
from tests.support.api import make_settings
from tests.support.cache import CountingRetriever, MemoryCache, claim, paper
from tests.support.fakes import FakeLLM, prompt_data

SUPPORTED = {
    "label": "supported",
    "confidence": 0.95,
    "sentence_numbers": [2],
    "explanation": "The trial supports the claim.",
}
PROOF = {"holds": True, "evidence_sentences": [1], "reason": "The proof holds."}
REJECT = {"holds": False, "evidence_sentences": [], "reason": "The proof fails."}


@pytest.mark.parametrize(
    ("fast_answer", "fast_proof"),
    [
        pytest.param({"confidence": 0.5}, PROOF, id="low-confidence"),
        pytest.param({}, REJECT, id="rejected-proof"),
        pytest.param({"sentence_numbers": [999]}, None, id="missing-citation"),
        pytest.param({"label": "contradicted"}, PROOF, id="contradiction"),
    ],
)
async def test_verifier_escalates_on_same_evidence(
    fast_answer: dict[str, object], fast_proof: dict[str, object] | None
) -> None:
    llm = FakeLLM(
        [SUPPORTED | fast_answer, *([fast_proof] if fast_proof else []), SUPPORTED, PROOF]
    )
    retriever = CountingRetriever(paper())
    graph = build_claim_graph(llm, retriever, verification_mode="routed")
    state = await graph.ainvoke({"claim": claim("This is the claim.")})
    [result] = state["results"]
    [citation] = result.verdict.citations
    assert (citation.doc_id, citation.sentence_index) == ("paper", 1)
    assert result.verdict.label == "supported"
    assert result.retries == 0
    assert len(retriever.searches) == 1
    first, second = [call for call in llm.calls if call.schema is VerifierAnswer]
    assert (first.tier, second.tier) == ("fast", "strong")
    assert prompt_data(first.prompt) == prompt_data(second.prompt)
    assert len(state["usage"]) == len(llm.calls)


async def test_no_escalation_for_proven_fast_verdict_and_cache_isolated_by_mode() -> None:
    llm = FakeLLM([SUPPORTED, PROOF] * 3)
    cache = VerdictCache(MemoryCache(), make_settings())
    retriever = CountingRetriever(paper())
    input_state: ClaimInput = {"claim": claim("This is the claim.")}
    for mode in ("strong", "routed", "fast"):
        graph = build_claim_graph(llm, retriever, verification_mode=mode, verdict_cache=cache)
        first = await graph.ainvoke(input_state)
        second = await graph.ainvoke(input_state)
        assert first["results"] == second["results"]
        assert not second["usage"]
    assert [call.tier for call in llm.calls if call.schema is VerifierAnswer] == [
        "strong",
        "fast",
        "fast",
    ]


async def test_routing_preserves_bounded_retrieval_retry() -> None:
    llm = FakeLLM(
        [
            SUPPORTED,
            REJECT,
            SUPPORTED,
            REJECT,
            {"queries": ["second search", "third search"]},
            SUPPORTED,
            PROOF,
        ]
    )
    graph = build_claim_graph(llm, CountingRetriever(paper()), verification_mode="routed")
    state = await graph.ainvoke({"claim": claim("This is the claim.")})
    assert state["results"][0].retries == 1
    assert state["results"][0].verdict.label == "supported"
    assert [call.tier for call in llm.calls if call.schema is VerifierAnswer] == [
        "fast",
        "strong",
        "fast",
    ]
