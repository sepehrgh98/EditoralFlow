"""Verify the call observer with no database or external model."""

import asyncio
from uuid import uuid4

import pytest

from app.llm.base import LLMOutputError, Usage, log_usage, usage_listener
from app.llm.context import call_context
from app.observability.client import ObservedClient, observe_client
from app.observability.ledger import (
    CallRecord,
    Ledger,
    LedgerRecord,
    StepRecord,
    capture_timings,
    measure_step,
)
from tests.support.api import make_settings
from tests.support.fakes import FakeAnswer, FakeCall, FakeLLM


async def test_observer_inherits_and_isolates_parallel_attribution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    records: list[LedgerRecord] = []
    ledger = Ledger("unused")
    monkeypatch.setattr(ledger, "record", records.append)
    review_id = uuid4()
    barrier = asyncio.Barrier(2)

    async def respond(call: FakeCall) -> FakeAnswer:
        await barrier.wait()
        return "private answer"

    client = ObservedClient(FakeLLM(responder=respond), ledger, make_settings())

    async def branch(agent: str) -> None:
        with call_context(agent=agent), measure_step("retrieval"):
            await client.generate("private prompt")

    with call_context(source="review", review_id=review_id, version=2), capture_timings(ledger):
        await asyncio.gather(branch("grammar"), branch("style"))
    with call_context(source="mcp", agent="verifier"):
        other = ObservedClient(FakeLLM(["done"]), ledger, make_settings())
        await other.generate("private query")

    calls = [record for record in records if isinstance(record, CallRecord)]
    steps = [record for record in records if isinstance(record, StepRecord)]
    assert {record.context.agent for record in calls[:2]} == {"grammar", "style"}
    assert all(record.context.review_id == review_id for record in calls[:2])
    assert all(record.context.version == 2 for record in [*calls[:2], *steps])
    assert {record.context.agent for record in steps} == {"grammar", "style"}
    assert calls[2].context.source == "mcp" and calls[2].context.review_id is None
    assert all(record.latency_ms >= 0 for record in records)
    assert "private" not in repr(records)


async def test_observer_keeps_billable_usage_on_a_failed_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import logging

    ledger = Ledger("unused")
    records: list[CallRecord] = []
    monkeypatch.setattr(ledger, "record", records.append)
    usage = Usage(model="fake-fast", input_tokens=11, output_tokens=5, latency_ms=9, cost_usd=0.01)

    async def respond(_call: FakeCall) -> FakeAnswer:
        log_usage(logging.getLogger(__name__), usage)
        return LLMOutputError("private failure details")

    client = ObservedClient(FakeLLM(responder=respond), ledger, make_settings())
    reported: list[Usage] = []
    token = usage_listener.set(reported.append)
    try:
        with call_context(source="eval", agent="grammar"), pytest.raises(LLMOutputError):
            await client.generate("private prompt")
        assert usage_listener.get() is not None
        assert reported == [usage]
    finally:
        usage_listener.reset(token)

    [failure] = records
    assert failure.usage == usage
    assert failure.error_kind == "LLMOutputError"
    assert "private" not in repr(failure)


async def test_no_database_leaves_the_model_client_unwrapped() -> None:
    fake = FakeLLM()
    for database_url in (None, ""):
        async with observe_client(fake, make_settings(database_url=database_url)) as (
            client,
            ledger,
        ):
            assert client is fake and ledger is None
