"""Measure how many gold paragraph claims the production extractor finds."""

from collections.abc import Sequence

from app.agents.claim_extractor import ClaimExtractor
from evals.core.datasets import Paragraph
from evals.core.judge import ClaimJudge
from evals.core.langsmith_upload import EvalExample
from evals.core.progress import report_progress


async def evaluate_extraction(
    extractor: ClaimExtractor,
    judge: ClaimJudge,
    paragraphs: Sequence[Paragraph],
    *,
    examples: list[EvalExample] | None = None,
) -> dict[str, object]:
    matched = 0
    predicted_count = 0
    gold_count = 0
    errors = []
    for completed, paragraph in enumerate(paragraphs, start=1):
        predictions = (await extractor.extract(paragraph.text)).content
        matches = await judge.match(paragraph, predictions)
        matched += len(matches)
        predicted_count += len(predictions)
        gold_count += len(paragraph.claims)
        missed = [claim.id for index, claim in enumerate(paragraph.claims) if index not in matches]
        matched_predictions = set(matches.values())
        extra = [
            claim.text
            for index, claim in enumerate(predictions)
            if index not in matched_predictions
        ]
        if examples is not None:
            examples.append(
                {
                    "inputs": {
                        "example_id": f"extraction:{paragraph.id}",
                        "paragraph": paragraph.text,
                    },
                    "reference": {"claims": [claim.text for claim in paragraph.claims]},
                    "outputs": {"claims": [claim.model_dump(mode="json") for claim in predictions]},
                    "scores": {
                        "extraction.precision": len(matches) / len(predictions)
                        if predictions
                        else 0.0,
                        "extraction.recall": len(matches) / len(paragraph.claims),
                    },
                }
            )
        if missed or extra:
            errors.append(
                {"paragraph_id": paragraph.id, "missed_claim_ids": missed, "extra": extra}
            )
        await report_progress("extraction", completed, len(paragraphs))

    return {
        "gold_claims": gold_count,
        "extracted_claims": predicted_count,
        "matched_claims": matched,
        "metrics": {
            "recall": matched / gold_count if gold_count else 0.0,
            "precision": matched / predicted_count if predicted_count else 0.0,
        },
        "errors": errors,
    }
