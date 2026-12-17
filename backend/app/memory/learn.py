"""Turn one editor's signals into habits with fixed rules. No model is involved (ADR 0050)."""

from collections.abc import Hashable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import log2
from typing import Literal

from app.memory.findings import Place, ReviewFinding, Section

type SignalAction = Literal["dismissed", "undone", "kept", "restored"]

MIN_DISMISSALS = 3
MIN_REVIEWS = 2
MIN_DISMISS_RATE = 0.8
HALF_LIFE = timedelta(days=60)
# Three fresh dismissals weigh 3, so on their own they last one half-life.
MIN_WEIGHT = 1.5
# One misspelled word says nothing about the next one.
_NEVER_LEARNED = {"spelling"}


@dataclass(frozen=True)
class HabitKey:
    section: Section
    category: str
    place: Place


@dataclass(frozen=True)
class Signal:
    """One click, oldest first in any sequence passed to this module."""

    key: HabitKey
    action: SignalAction
    at: datetime
    review: Hashable
    version: int
    ref: str
    quote: str


@dataclass(frozen=True)
class Habit:
    key: HabitKey
    dismissed: int
    total: int
    reviews: int  # Reviews with a dismissal
    active: bool
    fades_at: datetime  # When it switches off if no new dismissal arrives


def habit_key(finding: ReviewFinding) -> HabitKey | None:
    """What a signal on this finding teaches, or None when nothing may be learned from it."""
    if finding.category is None or finding.place is None or finding.category in _NEVER_LEARNED:
        return None
    return HabitKey(finding.section, finding.category, finding.place)


def _opinions(signals: Iterable[Signal]) -> list[Signal]:
    """The editor's final word on each distinct passage in each review."""
    by_finding = {(item.review, item.version, item.ref): item for item in signals}
    by_passage: dict[Hashable, Signal] = {}
    # A dict keeps a key's first position, so restore time order before the next pass.
    for item in sorted(by_finding.values(), key=lambda item: item.at):
        if item.action != "undone":
            by_passage[(item.review, item.quote)] = item
    return list(by_passage.values())


def evaluate_habit(key: HabitKey, signals: Sequence[Signal], now: datetime) -> Habit:
    """Apply the thresholds to the signals for one key."""
    opinions = _opinions(item for item in signals if item.key == key)
    dismissed = [item for item in opinions if item.action == "dismissed"]

    def weight(items: Iterable[Signal]) -> float:
        return sum(0.5 ** (max(now - item.at, timedelta()) / HALF_LIFE) for item in items)

    dismissed_weight = weight(dismissed)
    # Compare whole percents, or 4 of 5 clicks made seconds apart would fall just short of 80%.
    rate = round(dismissed_weight / weight(opinions), 2) if opinions else 0.0
    reviews = len({item.review for item in dismissed})
    # Every weight halves at the same pace, so waiting never changes the rate, only the total.
    fades_at = (
        now + HALF_LIFE * log2(dismissed_weight / MIN_WEIGHT)
        if dismissed_weight > MIN_WEIGHT
        else now
    )
    return Habit(
        key=key,
        dismissed=len(dismissed),
        total=len(opinions),
        reviews=reviews,
        active=len(dismissed) >= MIN_DISMISSALS
        and reviews >= MIN_REVIEWS
        and rate >= MIN_DISMISS_RATE
        and fades_at > now,
        fades_at=fades_at,
    )


def active_habits(signals: Sequence[Signal], now: datetime) -> list[Habit]:
    keys = dict.fromkeys(item.key for item in signals)
    return [habit for key in keys if (habit := evaluate_habit(key, signals, now)).active]
