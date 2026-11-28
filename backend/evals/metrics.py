"""Pure scoring functions for retrieval, verdicts and citations."""

from collections.abc import Iterable, Sequence, Set

from app.models.fact_check import Label

LABELS: tuple[Label, ...] = ("supported", "contradicted", "not_enough_info")
type RetrievalCase = tuple[Sequence[str], Set[str]]
type CitationKey = tuple[str, int]


def _ratio(numerator: int | float, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def recall_at_k(cases: Iterable[RetrievalCase], k: int) -> float:
    """Average the fraction of gold documents found per claim with gold evidence."""
    if k < 1:
        raise ValueError("k must be positive")
    recalls = [len(gold & set(ranked[:k])) / len(gold) for ranked, gold in cases if gold]
    return _ratio(sum(recalls), len(recalls))


def mean_reciprocal_rank(cases: Iterable[RetrievalCase]) -> float:
    """Average reciprocal first-hit ranks, counting misses as zero."""
    reciprocal_ranks = [
        next((1 / rank for rank, doc in enumerate(ranked, start=1) if doc in gold), 0.0)
        for ranked, gold in cases
        if gold
    ]
    return _ratio(sum(reciprocal_ranks), len(reciprocal_ranks))


def accuracy(gold: Sequence[Label], predicted: Sequence[Label]) -> float:
    return _ratio(
        sum(actual == guess for actual, guess in zip(gold, predicted, strict=True)), len(gold)
    )


def confusion_matrix(
    gold: Sequence[Label], predicted: Sequence[Label]
) -> dict[Label, dict[Label, int]]:
    """Count verdicts with gold labels as rows and predictions as columns."""
    matrix: dict[Label, dict[Label, int]] = {actual: dict.fromkeys(LABELS, 0) for actual in LABELS}
    for actual, guess in zip(gold, predicted, strict=True):
        matrix[actual][guess] += 1
    return matrix


def macro_f1(gold: Sequence[Label], predicted: Sequence[Label]) -> float:
    """Weight all three labels equally, with zero F1 for an absent label."""
    matrix = confusion_matrix(gold, predicted)
    scores = []
    for label in LABELS:
        gold_count = sum(matrix[label].values())
        predicted_count = sum(row[label] for row in matrix.values())
        scores.append(_ratio(2 * matrix[label][label], gold_count + predicted_count))
    return sum(scores) / len(LABELS)


def flip_rate(gold: Sequence[Label], predicted: Sequence[Label]) -> float:
    """Measure supported/contradicted swaps among claims with either gold verdict."""
    matrix = confusion_matrix(gold, predicted)
    flips = matrix["supported"]["contradicted"] + matrix["contradicted"]["supported"]
    eligible = sum(matrix["supported"].values()) + sum(matrix["contradicted"].values())
    return _ratio(flips, eligible)


def abstention_rate(predicted: Sequence[Label]) -> float:
    return _ratio(predicted.count("not_enough_info"), len(predicted))


def citation_precision_recall(
    gold: Iterable[CitationKey], predicted: Iterable[CitationKey]
) -> tuple[float, float]:
    """Score unique (abstract ID, sentence index) pairs against the gold set."""
    gold_keys = set(gold)
    predicted_keys = set(predicted)
    matches = len(gold_keys & predicted_keys)
    return _ratio(matches, len(predicted_keys)), _ratio(matches, len(gold_keys))
