"""Escalate uncertain fast verifier results to the strong model."""

from app.agents.critic import CriticAnswer
from app.agents.verifier import Verifier
from app.models.fact_check import ClaimResult, Label


class FastVerifier(Verifier):
    tier = "fast"


def escalation_reason(
    result: ClaimResult,
    stated_prediction: tuple[Label, float] | None,
    critique: CriticAnswer | None,
    threshold: float,
) -> str | None:
    label = result.verdict.label
    if stated_prediction is not None and stated_prediction[0] != label:
        return "The fast verdict had no valid citation."
    if critique is not None and not critique.holds:
        return "The proof critic rejected the fast verdict."
    if label == "contradicted":
        return "The fast model returned Contradicted."
    if result.confidence < threshold:
        return "The fast model's confidence was below the escalation threshold."
    return None
