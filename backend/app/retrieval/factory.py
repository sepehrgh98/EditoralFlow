"""Build and manage the configured retrieval pipeline."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from qdrant_client import AsyncQdrantClient

from app.agents.context import ContextAssembler
from app.agents.style_guide import StyleGuideAgent, load_style_guide
from app.cache.retrieval import CachedRetriever
from app.cache.storage import PostgresCache, cache_key
from app.core.config import Settings
from app.llm.base import LLMClient
from app.retrieval.base import Retriever
from app.retrieval.bm25 import BM25Retriever
from app.retrieval.corpus import Corpus, load_corpus
from app.retrieval.embeddings import Embedder
from app.retrieval.fusion import HybridRetriever
from app.retrieval.rerank import CrossEncoderReranker, Reranker, RerankingRetriever
from app.retrieval.vector import VectorRetriever, collection_name


async def build_context_assembler(settings: Settings, retriever: Retriever) -> ContextAssembler:
    """Reuse the document reranker when the retrieval mode already has one."""
    if isinstance(retriever, CachedRetriever):
        retriever = retriever.inner
    reranker = (
        retriever.reranker
        if isinstance(retriever, RerankingRetriever)
        else await asyncio.to_thread(CrossEncoderReranker, settings.reranker_model)
    )
    return ContextAssembler(reranker, settings.context_token_budget)


async def load_reranker(settings: Settings) -> Reranker:
    return await asyncio.to_thread(CrossEncoderReranker, settings.reranker_model)


async def build_style_guide_agent(
    settings: Settings, llm: LLMClient, reranker: Reranker | None = None
) -> StyleGuideAgent:
    guide = load_style_guide()
    reranker = reranker or await load_reranker(settings)
    retriever = RerankingRetriever(BM25Retriever(guide), reranker)
    return StyleGuideAgent(llm, retriever, guide)


@asynccontextmanager
async def build_retriever(
    settings: Settings, corpus: Corpus | None = None, *, cache: PostgresCache | None = None
) -> AsyncIterator[Retriever]:
    if corpus is None:
        corpus = load_corpus(settings.corpus_path)

    mode = settings.retriever
    client: AsyncQdrantClient | None = None
    try:
        retriever: Retriever
        if mode in ("vector", "hybrid", "hybrid_rerank"):
            client = AsyncQdrantClient(url=settings.qdrant_url)
            collection = collection_name(settings.embedding_model)
            if not await client.collection_exists(collection):
                raise RuntimeError(
                    f"Qdrant index {collection!r} is missing: run `make embed` first"
                )
            embedder = await asyncio.to_thread(Embedder, settings.embedding_model)
            retriever = VectorRetriever(corpus, embedder, client, collection)
            if mode != "vector":
                retriever = HybridRetriever(BM25Retriever(corpus), retriever)
        else:
            retriever = BM25Retriever(corpus)

        if mode in ("bm25_rerank", "hybrid_rerank"):
            reranker = await asyncio.to_thread(CrossEncoderReranker, settings.reranker_model)
            retriever = RerankingRetriever(
                retriever, reranker, candidates=settings.rerank_candidates
            )
        if cache is not None:
            settings_key = cache_key(
                mode,
                settings.embedding_model,
                settings.reranker_model,
                settings.rerank_candidates,
                settings.qdrant_url if client else None,
            )
            index_version = None
            if client is not None:
                vector_client = client
                alias = collection_name(settings.embedding_model)

                async def published_version() -> str | None:
                    try:
                        aliases = (await vector_client.get_aliases()).aliases
                    except Exception:
                        # The index could change without a verifiable version. Search directly.
                        return None
                    return next(
                        (item.collection_name for item in aliases if item.alias_name == alias),
                        None,
                    )

                index_version = published_version
            retriever = CachedRetriever(
                retriever, corpus, cache, settings_key=settings_key, index_version=index_version
            )
        yield retriever
    finally:
        if client is not None:
            await client.close()
