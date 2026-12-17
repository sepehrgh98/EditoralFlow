import pytest

from app.agents.verifier import Verifier
from app.retrieval.bm25 import BM25Retriever
from app.retrieval.corpus import Corpus, Document
from evals.core.datasets import SciFactClaim
from evals.runners.verifier import evaluate_verifier
from tests.support.fakes import FakeLLM


async def test_normal_and_oracle_score_the_same_evidence_bearing_claims() -> None:
    corpus = Corpus(
        [
            Document(doc_id="gold", title="Gold abstract", sentences=["Background.", "Evidence."]),
            Document(doc_id="other", title="Penguins", sentences=["Penguins swim."]),
        ]
    )
    claims = [
        SciFactClaim(1, "Penguins swim.", "supported", {"gold": ((1,),)}),
        SciFactClaim(2, "Penguins dive.", "not_enough_info", {}),
    ]
    abstain = {
        "label": "not_enough_info",
        "explanation": "Insufficient.",
        "sentence_numbers": [],
        "confidence": 0.85,
    }
    support = {
        "label": "supported",
        "explanation": "Confirmed.",
        "sentence_numbers": [2],
        "confidence": 0.85,
    }
    llm = FakeLLM([abstain, support, abstain])
    result = await evaluate_verifier(Verifier(llm), BM25Retriever(corpus), corpus, claims, top_k=1)

    assert len(llm.calls) == 3
    assert all(call.tier == "strong" for call in llm.calls)
    assert "Gold abstract" not in llm.calls[0].prompt
    assert "Penguins swim." in llm.calls[0].prompt
    assert "[1] Background." in llm.calls[1].prompt
    assert "[2] Evidence." in llm.calls[1].prompt
    assert "Penguins dive." in llm.calls[2].prompt

    normal_all = result["normal_all"]
    paired = result["paired"]
    assert isinstance(normal_all, dict)
    assert isinstance(paired, dict)
    assert normal_all["claims"] == 2
    assert normal_all["accuracy"] == 0.5
    assert paired["normal"]["claims"] == paired["oracle"]["claims"] == 1
    assert paired["normal"]["accuracy"] == 0
    assert paired["oracle"]["accuracy"] == 1
    assert paired["normal"]["citations"] == {"precision": 0.0, "recall": 0.0}
    assert paired["oracle"]["citations"] == {"precision": 1.0, "recall": 1.0}
    assert result["errors"] == {
        "normal": [
            {
                "claim_id": 1,
                "gold_label": "supported",
                "predicted_label": "not_enough_info",
                "gold_citations": [("gold", 1)],
                "predicted_citations": [],
            }
        ],
        "oracle": [],
    }


async def test_missing_gold_abstract_fails_before_calling_the_model() -> None:
    corpus = Corpus([Document(doc_id="a", title="Penguins", sentences=["Penguins swim."])])
    llm = FakeLLM()
    claims = [SciFactClaim(1, "Penguins swim.", "supported", {"missing": ((0,),)})]
    with pytest.raises(ValueError, match="gold abstract missing is missing"):
        await evaluate_verifier(Verifier(llm), BM25Retriever(corpus), corpus, claims, top_k=1)
    assert llm.calls == []
