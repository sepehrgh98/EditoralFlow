from collections.abc import Sequence
from pathlib import Path

FIXTURES = Path(__file__).parents[1] / "fixtures"
FIXTURE_CORPUS_PATH = FIXTURES / "scifact_corpus.jsonl"


class EqualScoreReranker:
    """Preserve input order in app tests without loading model weights."""

    def score(self, pairs: Sequence[tuple[str, str]]) -> list[float]:
        return [0.0] * len(pairs)
