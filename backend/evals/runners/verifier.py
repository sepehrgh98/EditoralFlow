"""Score the production verifier with retrieved and gold abstracts."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TypedDict

from app.agents.verifier import Verifier, VerifyResult
from app.models.fact_check import Claim, Label, Verdict
from app.retrieval.base import Passage, Retriever
from app.retrieval.corpus import Corpus
from evals.core.datasets import SciFactClaim
from evals.core.langsmith_upload import EvalExample
from evals.core.metrics import (
    CitationKey,
    abstention_rate,
    accuracy,
    citation_precision_recall,
    confusion_matrix,
    flip_rate,
    macro_f1,
)
from evals.core.progress import report_progress


class VerifierError(TypedDict):
    claim_id: int
    gold_label: str
    predicted_label: str
    gold_citations: list[CitationKey]
    predicted_citations: list[CitationKey]


@dataclass(frozen=True)
class Prediction:
    claim: SciFactClaim
    result: VerifyResult

    @property
    def verdict(self) -> Verdict:
        return self.result.verdict


def _score(rows: Sequence[Prediction]) -> dict[str, object]:
    gold: list[Label] = [row.claim.label for row in rows]
    predicted: list[Label] = [row.verdict.label for row in rows]
    usage = [row.result.usage for row in rows if row.result.usage is not None]
    costs = [call.cost_usd for call in usage]
    return {
        "claims": len(rows),
        "accuracy": accuracy(gold, predicted),
        "macro_f1": macro_f1(gold, predicted),
        "confusion_matrix": confusion_matrix(gold, predicted),
        "flip_rate": flip_rate(gold, predicted),
        "abstention_rate": abstention_rate(predicted),
        "model_calls": len(usage),
        "model_latency_ms_per_claim": sum(call.latency_ms for call in usage) / len(rows)
        if rows
        else 0.0,
        "cost_usd_per_claim": (
            sum(cost for cost in costs if cost is not None) / len(rows) if rows else 0.0
        )
        if None not in costs
        else None,
    }


def _citation_keys(row: Prediction) -> tuple[set[CitationKey], set[CitationKey]]:
    gold = {
        (doc_id, index)
        for doc_id, rationales in row.claim.evidence.items()
        for rationale in rationales
        for index in rationale
    }
    predicted = {(cite.doc_id, cite.sentence_index) for cite in row.verdict.citations}
    return gold, predicted


def _citation_scores(rows: Sequence[Prediction]) -> dict[str, float]:
    scores = [citation_precision_recall(*_citation_keys(row)) for row in rows]
    return {
        "precision": sum(precision for precision, _ in scores) / len(scores) if scores else 0.0,
        "recall": sum(recall for _, recall in scores) / len(scores) if scores else 0.0,
    }


def _errors(rows: Sequence[Prediction]) -> list[VerifierError]:
    errors: list[VerifierError] = []
    for row in rows:
        gold, predicted = _citation_keys(row)
        if row.claim.label != row.verdict.label or gold != predicted:
            errors.append(
                {
                    "claim_id": row.claim.id,
                    "gold_label": row.claim.label,
                    "predicted_label": row.verdict.label,
                    "gold_citations": sorted(gold),
                    "predicted_citations": sorted(predicted),
                }
            )
    return errors


def _gold_passages(claim: SciFactClaim, corpus: Corpus) -> list[Passage]:
    passages: list[Passage] = []
    for doc_id, rationales in claim.evidence.items():
        document = corpus.get(doc_id)
        if document is None:
            raise ValueError(f"SciFact claim {claim.id}: gold abstract {doc_id} is missing")
        if any(
            index < 0 or index >= len(document.sentences) for group in rationales for index in group
        ):
            raise ValueError(
                f"SciFact claim {claim.id}: invalid rationale index in abstract {doc_id}"
            )
        passages.append(Passage(document=document, score=1.0))
    return passages


async def evaluate_verifier(
    verifier: Verifier,
    retriever: Retriever,
    corpus: Corpus,
    claims: Sequence[SciFactClaim],
    *,
    top_k: int,
    examples: list[EvalExample] | None = None,
) -> dict[str, object]:
    gold_passages = {claim.id: _gold_passages(claim, corpus) for claim in claims}
    normal: list[Prediction] = []
    oracle: list[Prediction] = []
    for completed, record in enumerate(claims, start=1):
        claim = Claim(id=str(record.id), text=record.text, source_sentence=record.text)
        passages = await retriever.search(claim.text, k=top_k)
        normal.append(Prediction(record, await verifier.verify(claim, passages)))
        if gold_passages[record.id]:
            oracle.append(
                Prediction(record, await verifier.verify(claim, gold_passages[record.id]))
            )
        await report_progress("verifier", completed, len(claims))

    if examples is not None:
        for mode, rows in (("normal", normal), ("oracle", oracle)):
            for row in rows:
                gold, predicted = _citation_keys(row)
                scores = {f"verifier.{mode}.accuracy": float(row.claim.label == row.verdict.label)}
                if gold:
                    precision, recall = citation_precision_recall(gold, predicted)
                    scores.update(
                        {
                            f"verifier.{mode}.citation_precision": precision,
                            f"verifier.{mode}.citation_recall": recall,
                        }
                    )
                examples.append(
                    {
                        "inputs": {
                            "example_id": f"verifier:{mode}:{row.claim.id}",
                            "claim": row.claim.text,
                            "mode": mode,
                        },
                        "reference": {"label": row.claim.label, "citations": sorted(gold)},
                        "outputs": row.verdict.model_dump(mode="json"),
                        "scores": scores,
                    }
                )
    paired_normal = [row for row in normal if row.claim.evidence]
    return {
        "normal_all": _score(normal),
        "paired": {
            "normal": {**_score(paired_normal), "citations": _citation_scores(paired_normal)},
            "oracle": {**_score(oracle), "citations": _citation_scores(oracle)},
        },
        "errors": {"normal": _errors(normal), "oracle": _errors(oracle)},
    }
