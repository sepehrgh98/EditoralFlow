"""Find the editor's past verdict override on a similar claim. It is a hint, never a verdict."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.models.fact_check import Label
from app.retrieval.bm25 import BM25Retriever
from app.retrieval.corpus import Corpus, Document
from app.retrieval.rerank import Reranker

CANDIDATES = 20
# Chosen on sample claim pairs and checked with `make eval-precedents` (ADR 0051). The reranker
# recognises the same subject, not agreement: opposite claims also score above this.
SIMILARITY_CUTOFF = 4.0


@dataclass(frozen=True)
class Precedent:
    review_id: UUID
    claim_text: str
    ai_label: Label
    label: Label
    reason: str
    created_at: datetime


class PrecedentFinder:
    """Keyword search for candidates, then the reranker, as for papers."""

    def __init__(self, reranker: Reranker) -> None:
        self._reranker = reranker

    async def find(self, claim: str, past: Sequence[Precedent]) -> Precedent | None:
        """The most similar past override, or None. Equal scores go to the newest."""
        newest: dict[str, Precedent] = {}
        for item in sorted(past, key=lambda item: item.created_at):
            newest[_normalized(item.claim_text)] = item
        if not newest:
            return None

        documents = [
            Document(doc_id=key, title="", sentences=[item.claim_text])
            for key, item in newest.items()
        ]
        keywords = await asyncio.to_thread(BM25Retriever, Corpus(documents))
        hits = await keywords.search(claim, k=CANDIDATES)
        candidates = [newest[hit.document.doc_id] for hit in hits]
        if not candidates:
            return None

        # The model scores "query, passage" pairs, so the order matters. Both must be similar.
        texts = [item.claim_text for item in candidates]
        pairs = [(claim, text) for text in texts] + [(text, claim) for text in texts]
        scores = await asyncio.to_thread(self._reranker.score, pairs)
        similarity = map(min, scores[: len(texts)], scores[len(texts) :])
        score, best = max(
            zip(similarity, candidates, strict=True),
            key=lambda pair: (pair[0], pair[1].created_at),
        )
        return best if score >= SIMILARITY_CUTOFF else None


def _normalized(text: str) -> str:
    return " ".join(text.casefold().split())
