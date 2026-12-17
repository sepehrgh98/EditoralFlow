"""Match a review's style and grammar findings with the editor's habits. Claims never match."""

from collections.abc import Iterable

from app.memory.findings import ReviewFinding
from app.memory.learn import Habit, HabitKey, habit_key


def match_habits(findings: Iterable[ReviewFinding], habits: Iterable[Habit]) -> dict[str, HabitKey]:
    """The habit behind each finding that should be grouped, by finding ref."""
    active = {habit.key for habit in habits if habit.active}
    return {
        finding.ref: key
        for finding in findings
        if (key := habit_key(finding)) is not None and key in active
    }
