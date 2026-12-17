import json
from pathlib import Path

import pytest

from app.retrieval.bm25 import BM25Retriever
from app.retrieval.corpus import Corpus, Document
from evals.core.datasets import SciFactClaim
from evals.core.report import RetrievalScorecard, write_scorecard
from evals.runners.retrieval import evaluate_retrieval


@pytest.mark.asyncio
async def test_retrieval_scorecard(tmp_path: Path) -> None:
    corpus = Corpus(
        [
            Document(doc_id="a", title="Oranges", sentences=["Oranges grow on trees."]),
            Document(doc_id="b", title="Penguins", sentences=["Penguins swim."]),
        ]
    )
    claims = [
        SciFactClaim(1, "Oranges grow on trees.", "supported", {"a": ((0,),)}),
        SciFactClaim(2, "Penguins swim.", "contradicted", {"a": ((0,),)}),
        SciFactClaim(3, "Penguins swim.", "not_enough_info", {}),
    ]
    result = await evaluate_retrieval(BM25Retriever(corpus), claims)

    assert result["claims_searched"] == 3
    assert result["claims_scored"] == 2
    assert result["mean_search_ms"] > 0
    assert result["metrics"] == {"recall@1": 0.5, "recall@3": 0.5, "recall@10": 0.5, "mrr": 0.5}
    assert result["misses"] == [{"claim_id": 2, "gold_doc_ids": ["a"], "retrieved_doc_ids": ["b"]}]

    scorecard: RetrievalScorecard = {
        "dataset": "fixture",
        "retriever": "bm25",
        "git_commit": "test",
        **result,
    }
    path = write_scorecard(scorecard, tmp_path)
    assert path.name == "scorecard.json"
    assert path.parent.parent == tmp_path
    assert json.loads(path.read_text(encoding="utf-8")) == scorecard
    assert write_scorecard(scorecard, tmp_path) != path
