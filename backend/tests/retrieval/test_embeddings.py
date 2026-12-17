import sys
from types import SimpleNamespace

import numpy as np
import pytest

from app.core.config import DEFAULT_EMBEDDING_MODEL
from app.retrieval.embeddings import Embedder
from tests.support.fakes import FakeEmbedder


def test_embedder_batches_documents_and_prefixes_queries(monkeypatch: pytest.MonkeyPatch) -> None:
    query = "A claim"
    prefixed_query = "Represent this sentence for searching relevant passages: A claim"
    fake = FakeEmbedder(
        {"First paper": [1.0, 0.0], "Second paper": [0.0, 1.0], prefixed_query: [0.6, 0.8]}
    )
    calls: list[tuple[list[str], int]] = []

    class FakeModel:
        def __init__(self, model_name: str, *, device: str) -> None:
            assert model_name == DEFAULT_EMBEDDING_MODEL
            assert device == "cpu"

        def encode(
            self,
            texts: list[str],
            *,
            batch_size: int,
            normalize_embeddings: bool,
            show_progress_bar: bool,
        ) -> np.ndarray:
            assert normalize_embeddings
            assert not show_progress_bar
            calls.append((texts, batch_size))
            return np.array(fake.embed_documents(texts))

    monkeypatch.setitem(
        sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=FakeModel)
    )
    embedder = Embedder()

    assert embedder.embed_documents(["First paper", "Second paper"], batch_size=2) == [
        [1.0, 0.0],
        [0.0, 1.0],
    ]
    assert embedder.embed_query(query) == [0.6, 0.8]
    assert embedder.embed_documents([]) == []
    with pytest.raises(ValueError, match="batch_size must be positive"):
        embedder.embed_documents(["First paper"], batch_size=0)
    assert calls == [(["First paper", "Second paper"], 2), ([prefixed_query], 32)]
