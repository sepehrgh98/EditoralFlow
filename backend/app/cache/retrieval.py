"""Reuse ranked paper IDs and scores for an exact search on a versioned index."""

from collections.abc import Awaitable, Callable
from time import perf_counter

from pydantic import BaseModel, TypeAdapter, ValidationError

from app.cache.storage import PostgresCache, cache_key, normalized_text
from app.observability.ledger import record_cache_lookup
from app.retrieval.base import Passage, Retriever
from app.retrieval.corpus import Corpus

_RETRIEVAL_CACHE_VERSION = 1
_RETRIEVAL_TTL_SECONDS = 7 * 24 * 3600


class RankedPaper(BaseModel):
    doc_id: str
    score: float


_RANKED_PAPERS = TypeAdapter(list[RankedPaper])


class CachedRetriever(Retriever):
    def __init__(
        self,
        inner: Retriever,
        corpus: Corpus,
        cache: PostgresCache,
        *,
        settings_key: str,
        index_version: Callable[[], Awaitable[str | None]] | None = None,
    ) -> None:
        self.inner = inner
        self._corpus = corpus
        self._cache = cache
        self._settings_key = cache_key(
            _RETRIEVAL_CACHE_VERSION, settings_key, [doc.model_dump_json() for doc in corpus]
        )
        self._index_version = index_version

    async def search(self, query: str, k: int = 3) -> list[Passage]:
        normalized = normalized_text(query)
        if k <= 0 or not normalized:
            return []
        version = await self._index_version() if self._index_version else self._settings_key
        if version is None:
            return await self.inner.search(query, k=k)
        key = cache_key(self._settings_key, version, normalized, k)

        started = perf_counter()
        passages = self._restore(await self._cache.get("retrieval_cache", key))
        if passages is not None and await self._unchanged(version):
            record_cache_lookup(hit=True, latency_ms=(perf_counter() - started) * 1000)
            return passages

        record_cache_lookup(hit=False, latency_ms=(perf_counter() - started) * 1000)
        passages = await self.inner.search(normalized, k=k)
        if await self._unchanged(version):
            ranked = [
                RankedPaper(doc_id=passage.document.doc_id, score=passage.score)
                for passage in passages
            ]
            await self._cache.put(
                "retrieval_cache",
                key,
                _RANKED_PAPERS.dump_python(ranked, mode="json"),
                _RETRIEVAL_TTL_SECONDS,
            )
        return passages

    async def _unchanged(self, version: str) -> bool:
        return self._index_version is None or await self._index_version() == version

    def _restore(self, payload: object | None) -> list[Passage] | None:
        if payload is None:
            return None
        try:
            ranked = _RANKED_PAPERS.validate_python(payload)
        except ValidationError:
            return None
        passages = []
        for item in ranked:
            document = self._corpus.get(item.doc_id)
            if document is None:
                return None
            passages.append(Passage(document=document, score=item.score))
        return passages
