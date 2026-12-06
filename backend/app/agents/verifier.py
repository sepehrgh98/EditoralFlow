"""Verifier: judges one claim against retrieved abstracts, citing sentence numbers.

The model sees the selected source sentences numbered 1..N and answers with
numbers only. The code turns numbers into citations from the corpus, so a quote can
never be invented, and applies the proof-or-abstain guard (ADR 0008).
"""

from dataclasses import dataclass

from pydantic import BaseModel, Field

from app.agents.base import BaseAgent
from app.agents.context import NumberedSources, name_sources, number_sources
from app.llm.base import Usage
from app.models.fact_check import Citation, Claim, Label, Verdict
from app.retrieval.base import Passage

NO_SOURCE_EXPLANATION = "No relevant source was found in the library."


class VerdictAnswer(BaseModel):
    """The model's answer. Field order is the order the model writes them: reason first,
    then the evidence and label."""

    explanation: str = Field(description="One sentence on what the sources say about the claim.")
    sentence_numbers: list[int] = Field(
        description="Numbers of the source sentences the verdict relies on; empty if none."
    )
    label: Label = Field(
        description="supported, contradicted, or not_enough_info if the sources do not settle it."
    )


class VerifierAnswer(VerdictAnswer):
    confidence: float = Field(
        ge=0, le=1, description="Estimated probability that the verdict label is correct."
    )


@dataclass(frozen=True)
class VerifyResult:
    verdict: Verdict
    confidence: float
    usage: Usage | None  # None when no model call was needed
    stated_prediction: tuple[Label, float] | None = None


class BaseVerifier[Answer: VerdictAnswer](BaseAgent[Answer]):
    """Strong tier: judging evidence is the hard part."""

    slots = ("claim", "passages")
    tier = "strong"

    async def verify(self, claim: Claim, passages: list[Passage]) -> VerifyResult:
        return await self.verify_sources(claim, number_sources(passages))

    async def verify_sources(self, claim: Claim, sources: NumberedSources) -> VerifyResult:
        if not sources.sentences:
            # Nothing to judge against: abstain without asking the model
            verdict = Verdict(label="not_enough_info", explanation=NO_SOURCE_EXPLANATION)
            return VerifyResult(verdict=verdict, confidence=0.0, usage=None)

        response = await self.run(claim=claim.text, passages=sources.text)
        answer = response.content
        verdict = self._guard(answer, sources)
        stated = (answer.label, answer.confidence) if isinstance(answer, VerifierAnswer) else None
        confidence = stated[1] if stated is not None and verdict.label == answer.label else 0.0
        return VerifyResult(
            verdict=verdict,
            confidence=confidence,
            usage=response.usage,
            stated_prediction=stated,
        )

    @staticmethod
    def _guard(answer: VerdictAnswer, sources: NumberedSources) -> Verdict:
        """Proof or abstain: a verdict must rest on real sentences, or it becomes can't tell."""
        valid = list(dict.fromkeys(n for n in answer.sentence_numbers if n in sources.sentences))
        # The prompt calls the papers "Source A", "Source B"; readers see their titles instead.
        explanation = name_sources(answer.explanation, sources)

        if answer.label == "not_enough_info":
            return Verdict(label="not_enough_info", explanation=explanation)

        if not valid:
            return Verdict(
                label="not_enough_info",
                explanation=(
                    f"Downgraded from {answer.label}: no valid source sentence was cited. "
                    f"Model's reason: {explanation}"
                ),
            )

        citations = [
            Citation(
                doc_id=document.doc_id,
                title=document.title,
                sentence_index=index,
                text=document.sentences[index],
            )
            for document, index in (sources.sentences[n] for n in valid)
        ]
        return Verdict(label=answer.label, explanation=explanation, citations=citations)


class Verifier(BaseVerifier[VerifierAnswer]):
    name = "verifier"
    prompt_version = "4"
    output_schema = VerifierAnswer
