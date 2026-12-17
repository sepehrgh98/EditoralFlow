from pathlib import Path

import pytest
from qdrant_client import AsyncQdrantClient, models

from app.core.config import RetrieverMode, Settings
from app.retrieval import factory
from app.retrieval.base import Retriever
from app.retrieval.bm25 import BM25Retriever
from app.retrieval.corpus import Corpus, Document
from app.retrieval.fusion import HybridRetriever
from app.retrieval.rerank import RerankingRetriever
from app.retrieval.vector import VectorRetriever, collection_name
from tests.support.api import client_with
from tests.support.fakes import FakeEmbedder, FakeLLM, FakeReranker


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("bm25", BM25Retriever),
        ("vector", VectorRetriever),
        ("hybrid", HybridRetriever),
        ("bm25_rerank", RerankingRetriever),
        ("hybrid_rerank", RerankingRetriever),
    ],
)
async def test_factory_selects_a_working_retriever(
    monkeypatch: pytest.MonkeyPatch, mode: RetrieverMode, expected: type[Retriever]
) -> None:
    settings = Settings(llm_provider="ollama", retriever=mode)
    client = AsyncQdrantClient(":memory:")
    name = collection_name(settings.embedding_model)
    await client.create_collection(
        name, vectors_config=models.VectorParams(size=2, distance=models.Distance.COSINE)
    )
    await client.upsert(
        name, points=[models.PointStruct(id=1, vector=[1.0, 0.0], payload={"doc_id": "1"})]
    )
    monkeypatch.setattr(factory, "AsyncQdrantClient", lambda **kwargs: client)
    monkeypatch.setattr(factory, "Embedder", lambda name: FakeEmbedder({"statins": [1.0, 0.0]}))
    monkeypatch.setattr(
        factory,
        "CrossEncoderReranker",
        lambda name: FakeReranker({("statins", "Statins A result."): 2.0}),
    )
    corpus = Corpus([Document(doc_id="1", title="Statins", sentences=["A result."])])

    try:
        async with factory.build_retriever(settings, corpus) as retriever:
            assert isinstance(retriever, expected)
            [result] = await retriever.search("statins")
            assert result.document.doc_id == "1"
            if mode.endswith("_rerank"):
                assert result.score == 2.0
    finally:
        if mode in ("bm25", "bm25_rerank"):
            await client.close()


def test_app_fails_startup_for_missing_vector_index(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        factory, "AsyncQdrantClient", lambda **kwargs: AsyncQdrantClient(path=str(tmp_path))
    )
    with (
        pytest.raises(RuntimeError, match="run `make embed` first"),
        client_with(FakeLLM(), retriever="vector"),
    ):
        pytest.fail("App started without its vector index")
