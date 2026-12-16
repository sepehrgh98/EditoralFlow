from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from app.memory.precedents import SIMILARITY_CUTOFF, Precedent, PrecedentFinder
from evals.runners.precedents import evaluate_precedents, load_claim_pairs

START = datetime(2026, 12, 1, tzinfo=UTC)
CLAIM = "Vitamin D supplements reduce preterm birth."


class ScriptedReranker:
    """Scores by (query, passage). Pairs not listed score well below the cutoff."""

    def __init__(self, scores: dict[tuple[str, str], float]) -> None:
        self.scores = scores
        self.calls = 0

    def score(self, pairs: Sequence[tuple[str, str]]) -> list[float]:
        self.calls += 1
        return [self.scores.get(pair, -10.0) for pair in pairs]


def past(text: str, day: int = 0, review: UUID | None = None) -> Precedent:
    return Precedent(
        review or uuid4(), text, "contradicted", "supported", "Why.", START + timedelta(days=day)
    )


def both_ways(text: str, score: float) -> dict[tuple[str, str], float]:
    return {(CLAIM, text): score, (text, CLAIM): score}


async def test_returns_the_closest_override_at_or_above_the_cutoff() -> None:
    near, nearer = (
        past("Vitamin D lowers preterm birth risk."),
        past("Vitamin D cuts preterm birth."),
    )
    scores = both_ways(near.claim_text, SIMILARITY_CUTOFF) | both_ways(nearer.claim_text, 8)
    finder = PrecedentFinder(ScriptedReranker(scores))
    assert await finder.find(CLAIM, [nearer, near]) is nearer
    assert await finder.find(CLAIM, [near]) is near

    below = both_ways(near.claim_text, SIMILARITY_CUTOFF - 0.01)
    assert await PrecedentFinder(ScriptedReranker(below)).find(CLAIM, [near]) is None


async def test_both_directions_must_be_similar() -> None:
    item = past("Vitamin D and preterm birth were discussed.")
    one_way = ScriptedReranker({(CLAIM, item.claim_text): 9.0})
    assert await PrecedentFinder(one_way).find(CLAIM, [item]) is None


async def test_newest_override_wins_for_the_same_claim() -> None:
    old, new = past(CLAIM, 1), past(CLAIM.upper() + " ", 5)
    finder = PrecedentFinder(
        ScriptedReranker(both_ways(old.claim_text, 10) | both_ways(new.claim_text, 10))
    )
    assert await finder.find(CLAIM, [new, old]) is new


async def test_nothing_to_compare_does_not_run_the_reranker() -> None:
    reranker = ScriptedReranker({})
    finder = PrecedentFinder(reranker)
    assert await finder.find(CLAIM, []) is None
    assert await finder.find(CLAIM, [past("Inflation fell in March.")]) is None
    assert reranker.calls == 0


async def test_cutoff_evaluation_counts_missed_and_wrong_hints() -> None:
    pairs = load_claim_pairs()
    assert len({pair.id for pair in pairs}) == len(pairs) == 32
    assert sum(pair.hint_expected for pair in pairs) == 17
    result = await evaluate_precedents(pairs, PrecedentFinder(ScriptedReranker({})))
    assert (result["hints_shown"], result["wrong_hints"]) == (0, 0)
