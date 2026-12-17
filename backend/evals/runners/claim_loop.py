"""Evaluate the production claim workflow against labelled claims."""

from collections.abc import Sequence
from statistics import mean
from time import perf_counter
from typing import TypedDict

from app.models.fact_check import Claim, Label
from app.workflows.fact_check_graph import ClaimGraph
from evals.core.datasets import SciFactClaim
from evals.core.langsmith_upload import EvalExample
from evals.core.metrics import (
    abstention_rate,
    accuracy,
    accuracy_coverage_curve,
    citation_precision_recall,
    confidence_calibration,
    flip_rate,
    macro_f1,
)
from evals.core.progress import report_progress
from evals.fixtures.editor_overrides import EditorOverrideCase


class ClaimCase(TypedDict):
    claim_id: int | str
    gold_label: Label
    predicted_label: Label
    verified_label: Label
    confidence: float
    stated_label: Label | None
    stated_confidence: float | None
    evidence_passed: bool
    retries: int
    needs_review: bool
    critic_checks: int
    critic_rejections: int
    latency_ms: float
    cost_usd: float | None


async def evaluate_claim_loop(
    graph: ClaimGraph,
    claims: Sequence[SciFactClaim | EditorOverrideCase],
    *,
    examples: list[EvalExample] | None = None,
) -> dict[str, object]:
    cases: list[ClaimCase] = []
    coverage_outcomes: list[tuple[float, bool] | None] = []
    calibration_outcomes: list[tuple[float, bool]] = []
    citation_scores: list[tuple[float, float]] = []
    total = len(claims)
    for completed, record in enumerate(claims, start=1):
        claim = Claim(id=str(record.id), text=record.text, source_sentence=record.text)
        start = perf_counter()
        state = await graph.ainvoke({"claim": claim})
        elapsed_ms = (perf_counter() - start) * 1000
        [result] = state["results"]
        verified = state["verified"]
        evidence_passed = state["evidence_passed"]
        coverage_outcomes.append(
            (verified.confidence, verified.verdict.label == record.label)
            if evidence_passed and verified.verdict.label != "not_enough_info"
            else None
        )
        stated = state.get("stated_prediction")
        if stated is not None:
            label, confidence = stated
            calibration_outcomes.append((confidence, label == record.label))
        costs = [call.cost_usd for call in state["usage"]]
        case: ClaimCase = {
            "claim_id": record.id,
            "gold_label": record.label,
            "predicted_label": result.verdict.label,
            "verified_label": verified.verdict.label,
            "confidence": verified.confidence,
            "stated_label": stated[0] if stated is not None else None,
            "stated_confidence": stated[1] if stated is not None else None,
            "evidence_passed": evidence_passed,
            "retries": result.retries,
            "needs_review": result.needs_review,
            "critic_checks": state["critic_checks"],
            "critic_rejections": state["critic_rejections"],
            "latency_ms": elapsed_ms,
            "cost_usd": None if None in costs else sum(cost for cost in costs if cost is not None),
        }
        if isinstance(record, SciFactClaim) and record.evidence:
            gold_keys = {
                (doc_id, index)
                for doc_id, rationales in record.evidence.items()
                for rationale in rationales
                for index in rationale
            }
            predicted_keys = {
                (cite.doc_id, cite.sentence_index) for cite in result.verdict.citations
            }
            citation_scores.append(citation_precision_recall(gold_keys, predicted_keys))
        cases.append(case)
        if examples is not None:
            examples.append(
                {
                    "inputs": {"example_id": f"claim_loop:{record.id}", "claim": record.text},
                    "reference": {"label": record.label},
                    "outputs": result.model_dump(mode="json"),
                    "scores": {"claim_loop.accuracy": float(result.verdict.label == record.label)},
                }
            )
        await report_progress("claim_loop", completed, total)

    gold: list[Label] = [case["gold_label"] for case in cases]
    predicted: list[Label] = [case["predicted_label"] for case in cases]
    ece, bins = confidence_calibration(calibration_outcomes)
    checks = sum(case["critic_checks"] for case in cases)
    costs = [case["cost_usd"] for case in cases]
    return {
        "metrics": {
            "accuracy": accuracy(gold, predicted),
            "citation_precision": mean(p for p, _ in citation_scores) if citation_scores else None,
            "citation_recall": mean(r for _, r in citation_scores) if citation_scores else None,
            "macro_f1": macro_f1(gold, predicted),
            "flip_rate": flip_rate(gold, predicted),
            "abstention_rate": abstention_rate(predicted),
            "expected_calibration_error": ece,
            "retry_rate": sum(case["retries"] > 0 for case in cases) / total if total else 0.0,
            "critic_rejection_rate": sum(case["critic_rejections"] for case in cases) / checks
            if checks
            else None,
            "needs_review_rate": sum(case["needs_review"] for case in cases) / total
            if total
            else 0.0,
            "latency_ms_per_claim": sum(case["latency_ms"] for case in cases) / total
            if total
            else 0.0,
            "cost_usd_per_claim": (
                sum(cost for cost in costs if cost is not None) / total if total else 0.0
            )
            if None not in costs
            else None,
        },
        "citation_case_count": len(citation_scores),
        "accuracy_coverage": accuracy_coverage_curve(coverage_outcomes),
        "calibration_bins": bins,
        "cases": cases,
        "errors": [case for case in cases if case["gold_label"] != case["predicted_label"]],
    }
