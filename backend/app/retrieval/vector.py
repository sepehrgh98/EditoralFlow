"""Cosine retrieval over SciFact paper embeddings in Qdrant."""

import asyncio
import hashlib
from typing import Protocol

from qdrant_client import AsyncQdrantClient

from app.retrieval.base import Passage, Retriever
from app.retrieval.corpus import Corpus
from app.retrieval.embeddings import DEFAULT_EMBEDDING_MODEL

DEFAULT_QDRANT_URL = "http://localhost:6333"


def collection_name(model_name: str) -> str:
    if model_name == DEFAULT_EMBEDDING_MODEL:
        return "scifact__bge-small-en-v1.5"
    digest = hashlib.sha256(model_name.encode()).hexdigest()
    return f"scifact__{digest}"


class QueryEmbedder(Protocol):
    def embed_query(self, query: str) -> list[float]: ...


class VectorRetriever(Retriever):
    def __init__(
        self,
        corpus: Corpus,
        embedder: QueryEmbedder,
        client: AsyncQdrantClient,
        collection: str,
    ) -> None:
        self._corpus = corpus
        self._embedder = embedder
        self._client = client
        self._collection = collection

    async def search(self, query: str, k: int = 3) -> list[Passage]:
        if k <= 0 or not query.strip():
            return []

        vector = await asyncio.to_thread(self._embedder.embed_query, query)
        response = await self._client.query_points(
            collection_name=self._collection, query=vector, limit=k, with_payload=["doc_id"]
        )
        passages: list[Passage] = []
        for point in response.points:
            doc_id = (point.payload or {}).get("doc_id")
            if not isinstance(doc_id, str) or (document := self._corpus.get(doc_id)) is None:
                raise RuntimeError("Qdrant index does not match the corpus: run `make embed`")
            passages.append(Passage(document=document, score=point.score))
        return passages
