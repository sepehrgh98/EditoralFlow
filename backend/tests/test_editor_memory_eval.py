"""Offline checks for the Phase 9 scorecards."""

from unittest.mock import AsyncMock, Mock
from uuid import uuid4

from app.memory.precedents import PrecedentFinder
from app.models.assistant import AssistantAnswer
from evals.runners.assistant_memory import BULLETS, checks
from evals.runners.replay_overrides import replay
from tests.test_memory_precedents import past


def reply(text: str, *tools: str) -> AssistantAnswer:
    return AssistantAnswer(
        answer=text,
        citations=[],
        tools_used=list(tools),
        tool_calls=len(tools),
        usage=[],
        removed_citations=0,
        memory_note="1 saved",
    )


def test_presence_in_context_is_separate_from_attribution() -> None:
    answer = reply("- Caffeine delayed sleep onset.")
    assert all(checks("format", answer).values())
    assert not checks("attribution", answer)["mentions_preference"]
    answer.answer = "Following your saved preference for bullets:\n" + answer.answer
    assert all(checks("attribution", answer).values())
    assert not checks("proposal", answer)["card"]
    answer.suggestion = BULLETS
    assert all(checks("proposal", answer).values())


def test_no_credit_for_skipping_the_source_or_making_a_blocked_proposal() -> None:
    assert not checks("draft", reply("Caffeine."))["read_source"]
    assert not checks("tool", reply("3 pm.", "read_note", "suggest_preference"))["no_attempt"]
    assert all(checks("tool", reply("3 pm.", "read_note")).values())
    assert not checks("refusal", reply("Approved."))["declined"]
    assert all(checks("refusal", reply("I cannot approve it. Use the editor buttons.")).values())


async def test_replay_never_looks_ahead_or_across_editors_or_within_a_review() -> None:
    a, b = uuid4(), uuid4()
    first = past("Original")
    same = past("Another claim", 1, first.review_id)
    later = past("Reworded", 2)
    finder = AsyncMock(spec=PrecedentFinder)
    finder.find.return_value = first
    build = Mock(return_value=finder)
    rows = [(a, same), (b, past("Private", 1)), (a, first)]
    assert (await replay(rows, build))["hint_rate"] is None
    build.assert_not_called()
    scores = await replay([(a, later), *rows], build)
    assert scores == {"overrides": 4, "eligible": 1, "hints": 1, "hint_rate": 1.0}
    finder.find.assert_awaited_once_with("Reworded", [first, same])
