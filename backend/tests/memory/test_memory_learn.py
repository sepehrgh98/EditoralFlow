from datetime import UTC, datetime, timedelta

import pytest

from app.memory.findings import ReviewFinding
from app.memory.learn import HabitKey, Signal, SignalAction, evaluate_habit, habit_key

KEY = HabitKey("style", "STYLE-012", "headline")
NOW = datetime(2026, 6, 1, tzinfo=UTC)


def signal(
    review: int,
    action: SignalAction = "dismissed",
    *,
    days_ago: float = 0,
    version: int = 1,
    ref: str = "style:0",
    quote: str = "higher",
) -> Signal:
    return Signal(KEY, action, NOW - timedelta(days=days_ago), review, version, ref, quote)


def active(*signals: Signal, later: float = 0) -> bool:
    ordered = sorted(signals, key=lambda item: item.at)
    return evaluate_habit(KEY, ordered, NOW + timedelta(days=later)).active


def test_three_dismissals_across_two_reviews_form_a_habit() -> None:
    assert not active(signal(1), signal(2))
    one_review = [signal(1, ref=f"style:{n}", quote=f"higher {n}") for n in range(3)]
    assert not active(*one_review)
    assert active(*one_review[:2], signal(2))


@pytest.mark.parametrize("against", ["kept", "restored"])
def test_rate_must_reach_eighty_percent(against: SignalAction) -> None:
    three, four = [signal(n) for n in range(3)], [signal(n) for n in range(4)]
    assert not active(*three, signal(9, against))  # 75%
    assert active(*four, signal(9, against))  # 80%
    earlier = [signal(n, days_ago=1 / 1440) for n in range(4)]
    assert active(*earlier, signal(9, against))  # Still 80% when the last click is a minute newer


def test_recent_signals_weigh_more() -> None:
    old = [signal(n, days_ago=120) for n in range(8)]
    assert active(*old, *(signal(n, days_ago=120) for n in range(8, 10)))
    assert not active(*old, signal(20, "kept"))  # 8 of 9, but the old ones weigh 2 to 1


def test_habit_fades_without_new_dismissals_and_one_more_revives_it() -> None:
    three = [signal(n) for n in range(3)]
    habit = evaluate_habit(KEY, three, NOW)
    assert habit.fades_at == NOW + timedelta(days=60)
    assert active(*three, later=59)
    assert not active(*three, later=61)
    assert active(*three, signal(9, days_ago=-61), later=61)


def test_undo_is_neutral() -> None:
    three = [signal(n, days_ago=1) for n in range(3)]
    assert not active(*three, signal(2, "undone"))
    habit = evaluate_habit(KEY, [*three, signal(9, days_ago=1), signal(9, "undone")], NOW)
    assert (habit.dismissed, habit.total, habit.active) == (3, 3, True)


def test_same_words_in_one_review_count_once_with_the_latest_choice() -> None:
    versions = [signal(1, days_ago=4 - v, version=v) for v in (1, 2, 3)]
    assert evaluate_habit(KEY, [*versions, signal(2)], NOW).dismissed == 2
    changed = [signal(1, days_ago=2), signal(1, "kept", days_ago=1, version=2)]
    habit = evaluate_habit(KEY, changed, NOW)
    assert (habit.dismissed, habit.total) == (0, 1)


def test_undo_in_a_later_version_leaves_the_earlier_dismissal() -> None:
    habit = evaluate_habit(
        KEY,
        [
            signal(1, days_ago=3),
            signal(1, days_ago=2, version=2),
            signal(1, "undone", days_ago=1, version=2),
        ],
        NOW,
    )
    assert habit.dismissed == 1


def test_spelling_and_unclassified_findings_teach_nothing() -> None:
    assert habit_key(ReviewFinding("style:0", "style", "STYLE-012", "headline", "higher")) == KEY
    for category, place in (("spelling", "body"), (None, "body"), ("agreement", None)):
        finding = ReviewFinding("grammar:0", "grammar", category, place, "words")  # type: ignore[arg-type]
        assert habit_key(finding) is None
