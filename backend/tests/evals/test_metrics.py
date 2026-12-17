import pytest

from app.models.fact_check import Label
from evals.core.metrics import (
    RetrievalCase,
    abstention_rate,
    accuracy,
    citation_precision_recall,
    confusion_matrix,
    flip_rate,
    macro_f1,
    mean_reciprocal_rank,
    recall_at_k,
)

RETRIEVAL_CASES: list[RetrievalCase] = [
    (["a", "a", "b"], {"a", "b"}),
    (["x", "y", "z", "c"], {"c"}),
    (["x"], {"d"}),
    (["x"], set()),
]
GOLD: list[Label] = ["supported", "supported", "contradicted", "contradicted", "not_enough_info"]
PREDICTED: list[Label] = [
    "supported",
    "contradicted",
    "supported",
    "not_enough_info",
    "not_enough_info",
]


@pytest.mark.parametrize(("k", "expected"), [(1, 1 / 6), (3, 1 / 3), (10, 2 / 3)])
def test_recall_at_k(k: int, expected: float) -> None:
    assert recall_at_k(RETRIEVAL_CASES, k) == pytest.approx(expected)


def test_invalid_cutoff() -> None:
    with pytest.raises(ValueError, match="k must be positive"):
        recall_at_k(RETRIEVAL_CASES, 0)


def test_mean_reciprocal_rank() -> None:
    assert mean_reciprocal_rank(RETRIEVAL_CASES) == pytest.approx((1 + 1 / 4) / 3)


def test_accuracy() -> None:
    assert accuracy(GOLD, PREDICTED) == pytest.approx(2 / 5)


def test_confusion_matrix() -> None:
    assert confusion_matrix(GOLD, PREDICTED) == {
        "supported": {"supported": 1, "contradicted": 1, "not_enough_info": 0},
        "contradicted": {"supported": 1, "contradicted": 0, "not_enough_info": 1},
        "not_enough_info": {"supported": 0, "contradicted": 0, "not_enough_info": 1},
    }


def test_macro_f1() -> None:
    assert macro_f1(GOLD, PREDICTED) == pytest.approx((1 / 2 + 0 + 2 / 3) / 3)
    assert macro_f1(["supported"], ["supported"]) == pytest.approx(1 / 3)


def test_flip_and_abstention_rates() -> None:
    assert flip_rate(GOLD, PREDICTED) == pytest.approx(2 / 4)
    assert flip_rate(["not_enough_info"], ["supported"]) == 0
    assert abstention_rate(PREDICTED) == pytest.approx(2 / 5)


def test_citation_precision_recall() -> None:
    gold = [("a", 0), ("a", 1), ("b", 0)]
    predicted = [("a", 0), ("a", 0), ("c", 0)]
    assert citation_precision_recall(gold, predicted) == pytest.approx((1 / 2, 1 / 3))
    assert citation_precision_recall(gold, []) == (0, 0)
    assert citation_precision_recall([], predicted) == (0, 0)


def test_empty_inputs() -> None:
    assert recall_at_k([([], set())], 3) == 0
    assert mean_reciprocal_rank([([], set())]) == 0
    assert accuracy([], []) == 0
    assert macro_f1([], []) == 0
    assert flip_rate([], []) == 0
    assert abstention_rate([]) == 0
    assert citation_precision_recall([], []) == (0, 0)


@pytest.mark.parametrize("metric", [accuracy, confusion_matrix, macro_f1, flip_rate])
def test_verdict_metrics_reject_mismatched_lengths(metric) -> None:
    with pytest.raises(ValueError, match="zip"):
        metric(["supported"], [])
