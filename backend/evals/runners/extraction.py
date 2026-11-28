"""Measure how many gold paragraph claims the production extractor finds."""

from collections.abc import Sequence

from app.agents.claim_extractor import ClaimExtractor
from evals.datasets import Paragraph
from evals.judge import ClaimJudge


async def evaluate_extraction(
    extractor: ClaimExtractor, judge: ClaimJudge, paragraphs: Sequence[Paragraph]
) -> dict[str, object]:
    matched = 0
    predicted_count = 0
    gold_count = 0
    errors = []
    for paragraph in paragraphs:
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
        if missed or extra:
            errors.append(
                {"paragraph_id": paragraph.id, "missed_claim_ids": missed, "extra": extra}
            )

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
