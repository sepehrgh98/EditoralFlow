"""Check exact reuse across service lifetimes with Postgres and FakeLLM."""

import pytest
from psycopg import AsyncConnection

from app.cache.storage import PostgresCache
from tests.support.api import client_with
from tests.support.fact_check import fact_check_steps
from tests.support.fakes import FakeLLM

pytestmark = pytest.mark.integration


async def test_repeat_uses_both_caches_and_records_avoided_calls(database_url: str) -> None:
    article = {"article": "Statins cut heart deaths."}
    first_llm = FakeLLM(responder=fact_check_steps)
    with client_with(first_llm, database_url=database_url, fact_check_cache_enabled=True) as client:
        first = client.post("/fact-check", json=article)
        assert first.status_code == 200
    assert len(first_llm.calls) == 3

    second_llm = FakeLLM(responder=fact_check_steps)
    with client_with(
        second_llm, database_url=database_url, fact_check_cache_enabled=True
    ) as client:
        repeated = client.post("/fact-check", json=article)
        assert repeated.status_code == 200
        assert repeated.json() == first.json()
    assert len(second_llm.calls) == 1  # Only claim extraction still calls the model.

    with client_with(FakeLLM(), database_url=database_url) as client:
        response = client.get("/metrics/summary")
        assert response.status_code == 200
        metrics = response.json()
        assert metrics["calls"]["calls"] == 4
        assert metrics["calls"]["cached_calls"] == 2
        assert metrics["cache"]["hits"] == 2
        assert metrics["cache"]["retrieval_hits"] == 1
        assert metrics["cache"]["retrieval_hit_rate"] == 0.5

    async with await AsyncConnection.connect(database_url) as conn:
        rows = await (
            await conn.execute(
                "SELECT agent, cost_usd FROM llm_calls WHERE cache_hit ORDER BY agent"
            )
        ).fetchall()
    assert rows == [("critic", 0), ("verifier", 0)]


async def test_expired_cache_entries_are_ignored_and_can_be_replaced(database_url: str) -> None:
    cache = PostgresCache(database_url)
    await cache.initialize()
    await cache.put("retrieval_cache", "expired", [], 0)
    assert await cache.get("retrieval_cache", "expired") is None
    await cache.put("verdict_cache", "key", {"first": True}, 60)
    await cache.put("verdict_cache", "key", {"first": False}, 60)
    assert await cache.get("verdict_cache", "key") == {"first": True}
    async with await AsyncConnection.connect(database_url) as conn:
        await conn.execute("UPDATE verdict_cache SET expires_at = now() WHERE key = 'key'")
    assert await cache.get("verdict_cache", "key") is None
    await cache.put("verdict_cache", "key", {"first": False}, 60)
    assert await cache.get("verdict_cache", "key") == {"first": False}
