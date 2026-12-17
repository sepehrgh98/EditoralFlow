"""Evaluate ranked search results for the SciFact development claims."""

from collections.abc import Sequence
from time import perf_counter
from typing import TypedDict

from app.retrieval.base import Retriever
from evals.core.datasets import SciFactClaim
from evals.core.langsmith_upload import EvalExample
from evals.core.metrics import RetrievalCase, mean_reciprocal_rank, recall_at_k
from evals.core.progress import report_progress

CUTOFFS = (1, 3, 10)


class RetrievalMiss(TypedDict):
    claim_id: int
    gold_doc_ids: list[str]
    retrieved_doc_ids: list[str]


class RetrievalResult(TypedDict):
    claims_searched: int
    claims_scored: int
    mean_search_ms: float
    metrics: dict[str, float]
    misses: list[RetrievalMiss]


async def evaluate_retrieval(
    retriever: Retriever,
    claims: Sequence[SciFactClaim],
    *,
    examples: list[EvalExample] | None = None,
) -> RetrievalResult:
    cases: list[RetrievalCase] = []
    misses: list[RetrievalMiss] = []
    search_seconds = 0.0
    for completed, claim in enumerate(claims, start=1):
        started = perf_counter()
        passages = await retriever.search(claim.text, k=max(CUTOFFS))
        search_seconds += perf_counter() - started
        ranked = [passage.document.doc_id for passage in passages]
        gold = set(claim.evidence)
        if examples is not None:
            case = [(ranked, gold)]
            scores = (
                {f"retrieval.recall@{k}": recall_at_k(case, k) for k in CUTOFFS} if gold else {}
            )
            if gold:
                scores["retrieval.mrr"] = mean_reciprocal_rank(case)
            examples.append(
                {
                    "inputs": {"example_id": f"retrieval:{claim.id}", "claim": claim.text},
                    "reference": {"gold_doc_ids": sorted(gold)},
                    "outputs": {"retrieved_doc_ids": ranked},
                    "scores": scores,
                }
            )
        if gold:
            cases.append((ranked, gold))
            if gold.difference(ranked):
                misses.append(
                    {
                        "claim_id": claim.id,
                        "gold_doc_ids": sorted(gold),
                        "retrieved_doc_ids": ranked,
                    }
                )
        await report_progress("retrieval", completed, len(claims))

    metrics = {f"recall@{k}": recall_at_k(cases, k) for k in CUTOFFS}
    metrics["mrr"] = mean_reciprocal_rank(cases)
    return {
        "claims_searched": len(claims),
        "claims_scored": len(cases),
        "mean_search_ms": search_seconds * 1000 / len(claims) if claims else 0.0,
        "metrics": metrics,
        "misses": misses,
    }
