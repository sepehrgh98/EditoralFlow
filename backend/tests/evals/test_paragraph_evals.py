import json
from pathlib import Path

import pytest

from app.agents.claim_extractor import ClaimExtractor
from app.retrieval.bm25 import BM25Retriever
from app.retrieval.corpus import Corpus, Document
from app.workflows.fact_check_graph import build_fact_check_graph
from evals.core.datasets import Paragraph, SciFactClaim, load_paragraphs
from evals.core.judge import ClaimJudge, maximum_matching
from evals.runners.end_to_end import evaluate_end_to_end
from evals.runners.extraction import evaluate_extraction
from tests.support.fakes import FakeLLM

FIRST = SciFactClaim(1, "Penguins swim.", "supported", {"a": ((0,),)})
SECOND = SciFactClaim(2, "Penguins fly.", "contradicted", {"a": ((0,),)})
PARAGRAPH = Paragraph(
    "penguins", "Penguins swim. Let us look closer. Penguins fly.", (FIRST, SECOND)
)


def test_load_paragraph_resolves_claims_and_checks_labels(tmp_path: Path) -> None:
    path = tmp_path / "paragraphs.jsonl"
    row = {
        "id": PARAGRAPH.id,
        "sentences": [
            {"text": FIRST.text, "scifact_id": FIRST.id, "label": FIRST.label},
            {"text": "Let us look closer."},
            {"text": SECOND.text, "scifact_id": SECOND.id, "label": SECOND.label},
        ],
    }
    path.write_text(json.dumps(row), encoding="utf-8")
    assert load_paragraphs([FIRST, SECOND], path) == [PARAGRAPH]

    with pytest.raises(ValueError, match="invalid paragraph"):
        load_paragraphs([FIRST], path)


def test_matching_does_not_double_count_and_can_reassign() -> None:
    assert len(maximum_matching([[0], [0]])) == 1
    assert maximum_matching([[0, 1], [0]]) == {0: 1, 1: 0}


async def test_extraction_scores_missed_and_duplicate_paraphrases() -> None:
    extraction_llm = FakeLLM(
        [
            {
                "claims": [
                    {"text": FIRST.text, "source_sentence": FIRST.text},
                    {"text": "Penguins are able to swim.", "source_sentence": FIRST.text},
                ]
            }
        ]
    )
    judge_llm = FakeLLM([{"equivalent": True}, {"equivalent": False}, {"equivalent": False}])
    result = await evaluate_extraction(
        ClaimExtractor(extraction_llm), ClaimJudge(judge_llm), [PARAGRAPH]
    )
    assert result["metrics"] == {"recall": 0.5, "precision": 0.5}
    assert result["errors"] == [
        {
            "paragraph_id": PARAGRAPH.id,
            "missed_claim_ids": [SECOND.id],
            "extra": ["Penguins are able to swim."],
        }
    ]
    assert all(call.tier == "strong" for call in judge_llm.calls)


async def test_end_to_end_counts_wrong_and_missing_verdicts() -> None:
    llm = FakeLLM(
        [
            {"claims": [{"text": FIRST.text, "source_sentence": FIRST.text}]},
            {
                "label": "contradicted",
                "sentence_numbers": [1],
                "explanation": "Contradiction.",
                "confidence": 0.85,
            },
            {
                "holds": True,
                "evidence_sentences": [1],
                "reason": "The cited quote contradicts the claim.",
            },
        ]
    )
    corpus = Corpus([Document(doc_id="a", title="Penguins", sentences=[FIRST.text])])
    graph = build_fact_check_graph(llm, BM25Retriever(corpus))
    judge = ClaimJudge(FakeLLM([{"equivalent": False}]))
    result = await evaluate_end_to_end(graph, judge, [PARAGRAPH], max_concurrency=1)
    assert result["gold_claims"] == 2
    assert result["metrics"] == {"paragraph_verdict_accuracy": 0.0}
    assert result["errors"] == [
        {
            "paragraph_id": PARAGRAPH.id,
            "gold_claim_id": FIRST.id,
            "gold_label": "supported",
            "predicted_label": "contradicted",
            "predicted_claim": FIRST.text,
        },
        {
            "paragraph_id": PARAGRAPH.id,
            "gold_claim_id": SECOND.id,
            "gold_label": "contradicted",
            "predicted_label": None,
            "predicted_claim": None,
        },
    ]
