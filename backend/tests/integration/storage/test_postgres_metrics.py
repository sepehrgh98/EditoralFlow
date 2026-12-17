"""Read the public metrics shapes against seeded Postgres rows, without model calls."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from psycopg import AsyncConnection

from tests.support.api import client_with
from tests.support.fakes import FakeLLM

pytestmark = pytest.mark.integration


async def test_metrics_empty_database(database_url: str) -> None:
    model = FakeLLM()
    with client_with(model, database_url=database_url, corpus_path="missing") as client:
        summary = client.get("/metrics/summary")
        assert summary.status_code == 200
        data = summary.json()
        assert data["calls"]["calls"] == 0
        assert data["article_costs"]["median_cost_usd"] is None
        assert data["volume"]["failure_rate"] is None
        assert data["queue"]["oldest_waiting_seconds"] is None
        assert data["cache"]["hit_rate"] is None
        assert data["daily"] == []
        assert client.get("/metrics/agents").json()["steps"] == []
        assert client.get("/metrics/reviews").json()["reviews"] == []
        assert client.get("/metrics/summary", params={"window": "12d"}).status_code == 422
        assert client.get("/metrics/agents", params={"provider": "unknown"}).status_code == 422
        assert client.get("/metrics/reviews", params={"limit": 101}).status_code == 422
    assert not model.calls


async def test_metrics_aggregate_distinct_costs_latencies_and_review_volume(
    database_url: str,
) -> None:
    model = FakeLLM()
    with client_with(model, database_url=database_url, corpus_path="missing") as client:
        hosted, local, failed, queued = [
            UUID(client.post("/reviews", json={"article": "Private draft text."}).json()["id"])
            for _ in range(4)
        ]
        now = datetime.now(UTC)
        base = now - timedelta(hours=2)
        second = base + timedelta(seconds=1)
        earlier = now - timedelta(days=3)
        async with await AsyncConnection.connect(database_url) as conn, conn.cursor() as cursor:
            await cursor.executemany(
                "UPDATE reviews SET status = %s, current_version = %s, "
                "created_at = %s, updated_at = %s WHERE id = %s",
                [
                    ("approved", 2, earlier, second, hosted),
                    ("waiting_for_editor", 1, base, base, local),
                    ("failed", 1, base, base, failed),
                    ("queued", 1, base, base, queued),
                ],
            )
            await cursor.executemany(
                """
                INSERT INTO llm_calls (
                    review_id, version, source, agent, provider, model, tier, input_tokens,
                    output_tokens, latency_ms, cost_usd, cache_hit, ok, error_kind, created_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (
                        hosted,
                        1,
                        "review",
                        "verifier",
                        "anthropic",
                        "claude-sonnet-5-5",
                        "strong",
                        100,
                        10,
                        100,
                        0.02,
                        False,
                        True,
                        None,
                        earlier,
                    ),
                    (
                        hosted,
                        2,
                        "review",
                        "verifier",
                        "anthropic",
                        "claude-sonnet-5-5",
                        "strong",
                        100,
                        10,
                        300,
                        0.03,
                        False,
                        True,
                        None,
                        base,
                    ),
                    (
                        hosted,
                        2,
                        "review",
                        "verifier",
                        "anthropic",
                        "claude-sonnet-5-5",
                        "strong",
                        10000,
                        1000,
                        500,
                        0,
                        True,
                        True,
                        None,
                        second,
                    ),
                    (
                        hosted,
                        2,
                        "assistant",
                        "assistant",
                        "anthropic",
                        "claude-sonnet-5-5",
                        "strong",
                        100,
                        10,
                        300,
                        0.20,
                        False,
                        True,
                        None,
                        second,
                    ),
                    (
                        local,
                        1,
                        "review",
                        "grammar",
                        "ollama",
                        "qwen3:8b",
                        "fast",
                        10000,
                        2000,
                        100,
                        0,
                        False,
                        True,
                        None,
                        base,
                    ),
                    (
                        failed,
                        1,
                        "review",
                        "style",
                        "anthropic",
                        "claude-haiku-5-5",
                        "fast",
                        None,
                        None,
                        100,
                        None,
                        False,
                        False,
                        "LLMError",
                        base,
                    ),
                ],
            )
            await cursor.executemany(
                """
                INSERT INTO step_timings (
                    review_id, version, source, agent, step, latency_ms, created_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (hosted, 2, "review", "verifier", "retrieval", 100, base),
                    (hosted, 2, "review", "verifier", "retrieval", 300, base),
                ],
            )

        summary = client.get("/metrics/summary", params={"window": "24h"}).json()
        assert summary["calls"]["calls"] == 4
        assert summary["calls"]["cost_usd"] == pytest.approx(0.23)
        assert summary["calls"]["unpriced_calls"] == 1
        assert summary["calls"]["estimated_claude_cost_usd"] == pytest.approx(0.002)
        assert summary["cache"]["hit_rate"] == pytest.approx(0.2)
        assert summary["cache"]["estimated_saved_usd"] == pytest.approx(0.03)
        assert summary["article_costs"]["articles"] == 2
        assert summary["article_costs"]["median_cost_usd"] == pytest.approx(0.025)
        assert summary["article_costs"]["p90_cost_usd"] == pytest.approx(0.045)
        assert summary["volume"]["submitted"] == 3
        assert summary["volume"]["failure_rate"] == pytest.approx(1 / 3)
        assert summary["queue"]["queued"] == 1
        assert summary["queue"]["oldest_waiting_seconds"] >= 7200
        assert sum(day["articles"] for day in summary["daily"]) == 2
        assert sum(day["submitted"] for day in summary["daily"]) == 3

        local_summary = client.get(
            "/metrics/summary", params={"provider": "ollama", "window": "24h"}
        ).json()
        assert local_summary["calls"]["cost_usd"] == 0
        assert local_summary["article_costs"]["articles"] == 1
        assert local_summary["article_costs"]["median_cost_usd"] == 0
        assert local_summary["volume"]["submitted"] == 1
        assert local_summary["queue"]["queued"] == 1

        by_agent = client.get(
            "/metrics/agents", params={"window": "24h", "provider": "anthropic"}
        ).json()
        by_name = {item["agent"]: item for item in by_agent["agents"]}
        assert set(by_name) == {"verifier", "assistant", "style"}
        assert by_name["verifier"]["calls"] == 1
        assert by_name["verifier"]["latency_p50_ms"] == 300
        assert by_name["style"]["failed_calls"] == 1
        assert by_agent["steps"][0]["latency_p50_ms"] == 200
        assert by_agent["steps"][0]["latency_p95_ms"] == 290

        reviews = client.get("/metrics/reviews", params={"review_id": str(hosted)}).json()
        [review] = reviews["reviews"]
        assert reviews["window"] is None
        assert review["review_id"] == str(hosted)
        assert review["calls"]["calls"] == 3
        assert review["calls"]["cost_usd"] == pytest.approx(0.25)
        assert review["review_activity_ms"] == pytest.approx(1400)
        assert sum(agent["cost_usd"] for agent in review["agents"]) == pytest.approx(0.25)
        assert "Private draft text" not in repr(review)

        page = client.get("/metrics/reviews", params={"limit": 1}).json()
        assert page["has_more"]
        assert page["reviews"][0]["review_id"] == str(hosted)
        next_page = client.get("/metrics/reviews", params={"limit": 1, "offset": 1}).json()
        assert next_page["reviews"][0]["review_id"] != str(hosted)
    assert not model.calls


async def test_unknown_completed_article_cost_is_excluded_from_quantiles(database_url: str) -> None:
    with client_with(FakeLLM(), database_url=database_url, corpus_path="missing") as client:
        review = client.post("/reviews", json={"article": "Unpriced draft."})
        review_id = UUID(review.json()["id"])
        async with await AsyncConnection.connect(database_url) as conn:
            await conn.execute("UPDATE reviews SET status = 'approved' WHERE id = %s", (review_id,))
            await conn.execute(
                """
                INSERT INTO llm_calls (
                    review_id, version, source, agent, provider, model, tier,
                    latency_ms, ok, error_kind, created_at
                ) VALUES (%s, 1, 'review', 'grammar', 'anthropic', 'unknown-model', 'fast',
                          100, false, 'LLMError', now())
                """,
                (review_id,),
            )
        stats = client.get("/metrics/summary").json()["article_costs"]
        assert stats == {
            "articles": 1,
            "priced_articles": 0,
            "median_cost_usd": None,
            "p90_cost_usd": None,
        }
