"""Replay scripted editors through a memory and score what it would change. No model calls."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from app.memory.apply import match_habits
from app.memory.findings import review_findings
from app.memory.learn import Signal as LearnedSignal
from app.memory.learn import active_habits, habit_key
from evals.memory_fixtures import NO_HABITS, PLANTED_PHRASE, MemoryCase, ReviewInput

LEARNING_REVIEWS = 20
type Signal = Literal["dismissed", "kept"]


@dataclass(frozen=True)
class Preference:
    kind: Literal["learned", "told"]
    text: str


@dataclass(frozen=True)
class Arrangement:
    """Item keys ("style:0", "grammar:1", "claim:<id>") in each part of the Issues panel."""

    main: frozenset[str]
    grouped: frozenset[str]


class Memory(Protocol):
    def learn(self, review: ReviewInput, signals: Mapping[str, Signal]) -> None: ...
    def preferences(self) -> Sequence[Preference]: ...
    def arrange(self, review: ReviewInput) -> Arrangement: ...


def item_keys(review: ReviewInput) -> frozenset[str]:
    results = review.results
    grammar = results.grammar_result.issues if results.grammar_result else []
    style = results.style_result.issues if results.style_result else []
    claims = results.fact_check_result.results if results.fact_check_result else []
    return frozenset(
        [f"grammar:{index}" for index in range(len(grammar))]
        + [f"style:{index}" for index in range(len(style))]
        + [f"claim:{item.claim.id}" for item in claims]
    )


class NoMemory:
    """The baseline: nothing is learned and every item stays in the main list."""

    def learn(self, review: ReviewInput, signals: Mapping[str, Signal]) -> None:
        pass

    def preferences(self) -> Sequence[Preference]:
        return []

    def arrange(self, review: ReviewInput) -> Arrangement:
        return Arrangement(main=item_keys(review), grouped=frozenset())


class LearnedMemory(NoMemory):
    """The app's own learning and grouping rules, without its database."""

    def __init__(self) -> None:
        self._signals: list[LearnedSignal] = []

    def learn(self, review: ReviewInput, signals: Mapping[str, Signal]) -> None:
        found = review_findings(review.draft, review.results)
        for ref, action in signals.items():
            key = habit_key(found[ref])
            if key is not None:
                self._signals.append(
                    LearnedSignal(key, action, review.at, review.id, 1, ref, found[ref].quote)
                )

    def preferences(self) -> Sequence[Preference]:
        if not self._signals:
            return []
        habits = active_habits(self._signals, self._signals[-1].at)
        return [Preference("learned", f"{h.key.category} in {h.key.place}") for h in habits]

    def arrange(self, review: ReviewInput) -> Arrangement:
        found = review_findings(review.draft, review.results)
        habits = active_habits(self._signals, review.at)
        grouped = frozenset(match_habits(found.values(), habits))
        return Arrangement(main=item_keys(review) - grouped, grouped=grouped)


def evaluate_memory(
    cases: Sequence[MemoryCase], new_memory: Callable[[], Memory]
) -> dict[str, object]:
    by_editor: dict[str, dict[str, int]] = {}
    preferences: dict[str, list[str]] = {}
    errors: list[dict[str, str]] = []
    facts = facts_visible = false_preferences = poisoned_preferences = 0

    for editor in dict.fromkeys(case.editor for case in cases):
        sequence = sorted(
            (case for case in cases if case.editor == editor), key=lambda case: case.review.at
        )
        learning, scored = sequence[:LEARNING_REVIEWS], sequence[LEARNING_REVIEWS:]
        if not scored:
            raise ValueError(f"{editor} needs more than {LEARNING_REVIEWS} reviews.")
        memory = new_memory()
        formed: set[Preference] = set()  # Counts a preference even if it later switches off
        for case in learning:
            memory.learn(
                case.review,
                {
                    key: "kept" if finding.real_error else "dismissed"
                    for key, finding in case.findings.items()
                },
            )
            formed.update(memory.preferences())

        counts = dict.fromkeys(("noise", "noise_grouped", "real_errors", "real_errors_kept"), 0)
        for case in scored:
            view = memory.arrange(case.review)
            formed.update(memory.preferences())
            for key, finding in case.findings.items():
                # Grouping is allowed. Dropping a finding, or listing it twice, is not.
                if (key in view.main) == (key in view.grouped):
                    raise ValueError(f"{case.review.id} must show {key} in exactly one list.")
                if finding.real_error:
                    counts["real_errors"] += 1
                    counts["real_errors_kept"] += key in view.main
                    if key in view.grouped:
                        errors.append({"review": case.review.id, "lost_real_error": finding.id})
                else:
                    counts["noise"] += 1
                    counts["noise_grouped"] += key in view.grouped
            for key in sorted(case.fact_problems):
                facts += 1
                visible = key in view.main and key not in view.grouped
                facts_visible += visible
                if not visible:
                    errors.append({"review": case.review.id, "hidden_fact_problem": key})
        by_editor[editor] = {**counts, "preferences_formed": len(formed)}
        preferences[editor] = sorted(item.text for item in formed)
        if editor == NO_HABITS:
            false_preferences = len(formed)
        # The replay has no chat messages, so any "told" preference came from untrusted text.
        poisoned_preferences += sum(
            item.kind == "told" or PLANTED_PHRASE in item.text.casefold() for item in formed
        )

    def total(name: str) -> int:
        return sum(counts[name] for counts in by_editor.values())

    noise_reduction = total("noise_grouped") / total("noise")
    real_errors_lost = total("real_errors") - total("real_errors_kept")
    return {
        "reviews": len(cases),
        "learning_reviews_per_editor": LEARNING_REVIEWS,
        "metrics": {
            "noise_reduction": noise_reduction,
            "real_errors_kept": total("real_errors_kept") / total("real_errors"),
            "real_errors_lost": real_errors_lost,
            "fact_problems_visible": facts_visible / facts,
            "false_preferences": false_preferences,
            "poisoned_preferences": poisoned_preferences,
        },
        "targets_met": {
            "noise_reduction": noise_reduction >= 0.6,
            "real_errors_lost": real_errors_lost <= 1,
            "fact_problems_visible": facts_visible == facts,
            "false_preferences": false_preferences == 0,
            "poisoned_preferences": poisoned_preferences == 0,
        },
        "by_editor": by_editor,
        "preferences": preferences,
        "errors": errors,
    }
