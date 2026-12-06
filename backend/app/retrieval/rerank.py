"""Rescore first-stage search results with a local cross-encoder."""

import asyncio
from collections.abc import Sequence
from typing import Protocol

from app.core.config import DEFAULT_RERANKER_MODEL
from app.observability.ledger import measure_step
from app.retrieval.base import Passage, Retriever


class Reranker(Protocol):
    def score(self, pairs: Sequence[tuple[str, str]]) -> list[float]: ...


class CrossEncoderReranker:
    """Score each query and paper together on the CPU."""

    def __init__(self, model_name: str = DEFAULT_RERANKER_MODEL) -> None:
        try:
            from sentence_transformers import CrossEncoder  # pyright: ignore[reportMissingImports]
        except ModuleNotFoundError as exc:
            if exc.name != "sentence_transformers":
                raise
            raise RuntimeError(
                "Install the embeddings extra with uv sync --extra embeddings."
            ) from exc

        self._model = CrossEncoder(model_name, device="cpu")

    def score(self, pairs: Sequence[tuple[str, str]]) -> list[float]:
        if not pairs:
            return []
        return self._model.predict(list(pairs), show_progress_bar=False).tolist()


class RerankingRetriever(Retriever):
    """Keep the best cross-encoder results from a bounded candidate set."""

    def __init__(self, inner: Retriever, reranker: Reranker, candidates: int = 20) -> None:
        if candidates < 1:
            raise ValueError("candidates must be positive")
        self._inner = inner
        self.reranker = reranker
        self._candidates = candidates

    async def search(self, query: str, k: int = 3) -> list[Passage]:
        if k <= 0 or not query.strip():
            return []

        passages = await self._inner.search(query, k=self._candidates)
        if not passages:
            return []

        pairs = [(query, f"{hit.document.title} {hit.document.text}") for hit in passages]
        with measure_step("reranking"):
            scores = await asyncio.to_thread(self.reranker.score, pairs)
        results = [
            Passage(document=hit.document, score=score)
            for hit, score in zip(passages, scores, strict=True)
        ]
        return sorted(results, key=lambda hit: hit.score, reverse=True)[:k]
