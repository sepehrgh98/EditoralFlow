"""Grade verdicts produced by the full fact-check graph on paragraphs."""

from collections.abc import Sequence

from app.workflows.fact_check_graph import FactCheckGraph, run_fact_check
from evals.core.datasets import Paragraph
from evals.core.judge import ClaimJudge
from evals.core.langsmith_upload import EvalExample
from evals.core.progress import report_progress


async def evaluate_end_to_end(
    graph: FactCheckGraph,
    judge: ClaimJudge,
    paragraphs: Sequence[Paragraph],
    *,
    max_concurrency: int,
    examples: list[EvalExample] | None = None,
) -> dict[str, object]:
    correct = 0
    gold_count = 0
    errors = []
    for completed, paragraph in enumerate(paragraphs, start=1):
        response, _ = await run_fact_check(graph, paragraph.text, max_concurrency=max_concurrency)
        matches = await judge.match(paragraph, [result.claim for result in response.results])
        gold_count += len(paragraph.claims)
        previous_correct = correct
        for index, gold in enumerate(paragraph.claims):
            prediction_index = matches.get(index)
            prediction = (
                response.results[prediction_index] if prediction_index is not None else None
            )
            if prediction is not None and prediction.verdict.label == gold.label:
                correct += 1
            else:
                errors.append(
                    {
                        "paragraph_id": paragraph.id,
                        "gold_claim_id": gold.id,
                        "gold_label": gold.label,
                        "predicted_label": prediction.verdict.label if prediction else None,
                        "predicted_claim": prediction.claim.text if prediction else None,
                    }
                )
        if examples is not None:
            examples.append(
                {
                    "inputs": {"example_id": f"e2e:{paragraph.id}", "paragraph": paragraph.text},
                    "reference": {
                        "claims": [
                            {"text": claim.text, "label": claim.label} for claim in paragraph.claims
                        ],
                    },
                    "outputs": response.model_dump(mode="json"),
                    "scores": {
                        "e2e.accuracy": (correct - previous_correct) / len(paragraph.claims)
                    },
                }
            )
        await report_progress("e2e", completed, len(paragraphs))
    return {
        "gold_claims": gold_count,
        "correct_verdicts": correct,
        "metrics": {"paragraph_verdict_accuracy": correct / gold_count if gold_count else 0.0},
        "errors": errors,
    }
