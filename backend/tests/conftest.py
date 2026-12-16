"""Shared test helpers."""

from collections.abc import Sequence
from pathlib import Path

import pytest

from app.core.config import Settings
from app.retrieval import factory
from app.retrieval.corpus import Corpus, load_corpus

FIXTURES = Path(__file__).parent / "fixtures"
FIXTURE_CORPUS_PATH = FIXTURES / "scifact_corpus.jsonl"


@pytest.fixture
def corpus() -> Corpus:
    """The tiny fictional corpus: 5 abstracts, never the real download."""
    return load_corpus(FIXTURE_CORPUS_PATH)


class EqualScoreReranker:
    """Preserve input order in app tests without loading model weights."""

    def score(self, pairs: Sequence[tuple[str, str]]) -> list[float]:
        return [0.0] * len(pairs)


@pytest.fixture(autouse=True)
def local_reranker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(factory, "CrossEncoderReranker", lambda name: EqualScoreReranker())


@pytest.fixture(autouse=True)
def ignore_local_env_file(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep a developer's backend/.env out of the tests. Live tests need its provider settings."""
    if request.node.get_closest_marker("live") is None:
        monkeypatch.setitem(Settings.model_config, "env_file", None)
