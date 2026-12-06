"""Reuse a decisive, proof-checked verdict on exactly the same evidence."""

from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from app.agents.context import NumberedSources
from app.cache.storage import PostgresCache, cache_key, normalized_text
from app.core.config import Settings
from app.llm.base import ModelTier, Usage
from app.models.fact_check import Citation, Verdict

_VERDICT_CACHE_VERSION = 1
_VERDICT_TTL_SECONDS = 24 * 3600


class CachedProof(BaseModel):
    label: Literal["supported", "contradicted"]
    explanation: str
    confidence: float = Field(ge=0, le=1)
    sentence_numbers: list[int] = Field(min_length=1)
    verifier_usage: Usage
    verifier_tier: ModelTier = "strong"
    critic_usage: Usage

    def restore(self, sources: NumberedSources) -> Verdict | None:
        citations = []
        for number in self.sentence_numbers:
            if number not in sources.sentences:
                return None
            document, index = sources.sentences[number]
            citations.append(
                Citation(
                    doc_id=document.doc_id,
                    title=document.title,
                    sentence_index=index,
                    text=document.sentences[index],
                )
            )
        return Verdict(label=self.label, explanation=self.explanation, citations=citations)


class VerdictCache:
    def __init__(self, cache: PostgresCache, settings: Settings) -> None:
        self._cache = cache
        self.provider = settings.llm_provider
        models = (
            (
                settings.ollama_fast_model,
                settings.ollama_strong_model,
                settings.ollama_host,
                settings.ollama_num_ctx,
                settings.ollama_think,
                settings.ollama_temperature,
                settings.ollama_seed,
            )
            if self.provider == "ollama"
            else (settings.anthropic_fast_model, settings.anthropic_strong_model)
        )
        self._model_key = cache_key(self.provider, models, settings.llm_max_tokens)

    def key(self, text: str, sources: NumberedSources, prompts: str) -> str:
        return cache_key(
            _VERDICT_CACHE_VERSION,
            self._model_key,
            prompts,
            normalized_text(text),
            [(number, doc.doc_id, index) for number, (doc, index) in sources.sentences.items()],
            sources.text,
        )

    async def get(self, key: str) -> CachedProof | None:
        payload = await self._cache.get("verdict_cache", key)
        if payload is None:
            return None
        try:
            return CachedProof.model_validate(payload)
        except ValidationError:
            return None

    async def put(
        self,
        key: str,
        sources: NumberedSources,
        verdict: Verdict,
        confidence: float,
        verifier_usage: Usage,
        critic_usage: Usage,
        *,
        verifier_tier: ModelTier = "strong",
    ) -> None:
        if verdict.label == "not_enough_info" or not verdict.citations:
            return
        numbers = {
            (document.doc_id, index): number
            for number, (document, index) in sources.sentences.items()
        }
        proof = CachedProof(
            label=verdict.label,
            explanation=verdict.explanation,
            confidence=confidence,
            sentence_numbers=[
                numbers[(item.doc_id, item.sentence_index)] for item in verdict.citations
            ],
            verifier_usage=verifier_usage,
            verifier_tier=verifier_tier,
            critic_usage=critic_usage,
        )
        await self._cache.put(
            "verdict_cache", key, proof.model_dump(mode="json"), _VERDICT_TTL_SECONDS
        )
