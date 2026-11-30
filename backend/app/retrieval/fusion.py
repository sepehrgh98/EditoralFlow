"""Merge keyword and vector rankings with reciprocal rank fusion."""

import asyncio
from collections.abc import Sequence

from app.retrieval.base import Passage, Retriever
from app.retrieval.corpus import Document


def reciprocal_rank_fusion(lists: Sequence[Sequence[Passage]], k: int = 60) -> list[Passage]:
    """Sum reciprocal ranks per paper, with ties in first-seen order."""
    if k < 0:
        raise ValueError("RRF k must be nonnegative")

    documents: dict[str, Document] = {}
    scores: dict[str, float] = {}
    for ranking in lists:
        seen: set[str] = set()
        for rank, passage in enumerate(ranking, start=1):
            doc_id = passage.document.doc_id
            if doc_id in seen:
                continue
            seen.add(doc_id)
            documents.setdefault(doc_id, passage.document)
            scores[doc_id] = scores.get(doc_id, 0.0) + 1 / (k + rank)

    return [
        Passage(document=documents[doc_id], score=scores[doc_id])
        for doc_id in sorted(scores, key=scores.__getitem__, reverse=True)
    ]


class HybridRetriever(Retriever):
    """Fuse the top 20 results from each retriever."""

    def __init__(self, keyword: Retriever, vector: Retriever) -> None:
        self._keyword = keyword
        self._vector = vector

    async def search(self, query: str, k: int = 3) -> list[Passage]:
        if k <= 0 or not query.strip():
            return []

        rankings = await asyncio.gather(
            self._keyword.search(query, k=20),
            self._vector.search(query, k=20),
        )
        return reciprocal_rank_fusion(rankings)[:k]
