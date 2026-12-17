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


def accuracy_coverage_curve(
    outcomes: Sequence[tuple[float, bool] | None],
) -> list[dict[str, float | int | None]]:
    """Sweep confidence cutoffs for decisive verdicts that passed the evidence gate."""
    eligible = [outcome for outcome in outcomes if outcome is not None]
    thresholds = sorted({0.0, 1.0, *(score for score, _ in eligible)})
    curve: list[dict[str, float | int | None]] = []
    for threshold in thresholds:
        answered = [correct for score, correct in eligible if score >= threshold]
        curve.append(
            {
                "threshold": threshold,
                "answered": len(answered),
                "coverage": _ratio(len(answered), len(outcomes)),
                "accuracy": sum(answered) / len(answered) if answered else None,
            }
        )
    return curve


def confidence_calibration(
    outcomes: Iterable[tuple[float, bool]],
) -> tuple[float | None, list[dict[str, float | int | None]]]:
    """Decile reliability bins and sample-weighted expected calibration error."""
    groups: list[list[tuple[float, bool]]] = [[] for _ in range(10)]
    for confidence, correct in outcomes:
        groups[min(int(confidence * 10), 9)].append((confidence, correct))

    bins: list[dict[str, float | int | None]] = []
    total = sum(map(len, groups))
    error = 0.0
    for index, group in enumerate(groups):
        count = len(group)
        mean = sum(confidence for confidence, _ in group) / count if count else None
        observed = sum(correct for _, correct in group) / count if count else None
        if mean is not None and observed is not None:
            error += _ratio(count, total) * abs(mean - observed)
        bins.append(
            {
                "lower": index / 10,
                "upper": (index + 1) / 10,
                "claims": count,
                "mean_confidence": mean,
                "accuracy": observed,
            }
        )
    return (error if total else None), bins
