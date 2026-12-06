"""Aggregate Postgres ledger rows without reading any draft or prompt text."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from typing import LiteralString
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row
from psycopg.types.json import Jsonb

from app.llm.pricing import PRICES_PER_MILLION
from app.models.metrics import (
    AgentMetrics,
    AgentMetricsResponse,
    ArticleCosts,
    CacheMetrics,
    CallMetrics,
    DailyMetrics,
    MetricsProvider,
    MetricsScope,
    MetricsSummary,
    MetricsWindow,
    QueueMetrics,
    ReviewMetrics,
    ReviewMetricsResponse,
    ReviewVolume,
    StepMetrics,
)

_WINDOWS = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}

# Apply the product's existing price table to recorded token counts. A missing price
# or token count yields SQL NULL so that an unknown estimate is never fabricated.
_PRICED_CALLS: LiteralString = """
    SELECT c.*, CASE WHEN provider = 'ollama' OR cache_hit THEN 0 ELSE cost_usd END AS actual_cost,
           CASE WHEN provider = 'ollama' THEN
               (input_tokens * (rate.tokens ->> 0)::double precision
                + output_tokens * (rate.tokens ->> 1)::double precision) / 1000000
           END AS claude_cost,
           CASE WHEN cache_hit THEN
               CASE WHEN provider = 'ollama' THEN 0 ELSE
                   (input_tokens * (rate.tokens ->> 0)::double precision
                    + output_tokens * (rate.tokens ->> 1)::double precision) / 1000000
               END
           END AS saved_cost
    FROM llm_calls c
    CROSS JOIN LATERAL (
        SELECT %(prices)s::jsonb -> (CASE
            WHEN c.provider = 'ollama' THEN
                CASE WHEN c.tier = 'fast' THEN %(fast_model)s ELSE %(strong_model)s END
            ELSE c.model
        END) AS tokens
    ) rate
    WHERE (%(provider)s::text IS NULL OR c.provider = %(provider)s)
"""

_CALL_TOTALS: LiteralString = """
    count(*) FILTER (WHERE NOT cache_hit) AS calls,
    count(*) FILTER (WHERE cache_hit) AS cached_calls,
    count(*) FILTER (WHERE NOT ok) AS failed_calls,
    coalesce(sum(input_tokens) FILTER (WHERE NOT cache_hit), 0) AS input_tokens,
    coalesce(sum(output_tokens) FILTER (WHERE NOT cache_hit), 0) AS output_tokens,
    coalesce(sum(actual_cost), 0) AS cost_usd,
    count(*) FILTER (WHERE actual_cost IS NULL) AS unpriced_calls,
    sum(claude_cost) FILTER (WHERE NOT cache_hit) AS estimated_claude_cost_usd,
    coalesce(sum(latency_ms) FILTER (WHERE NOT cache_hit), 0) AS latency_ms,
    percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms)
        FILTER (WHERE NOT cache_hit) AS latency_p50_ms,
    percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms)
        FILTER (WHERE NOT cache_hit) AS latency_p95_ms
"""

_ARTICLE_COSTS: LiteralString = """
    count(*) AS articles,
    count(cost) AS priced_articles,
    percentile_cont(0.5) WITHIN GROUP (ORDER BY cost) AS median_cost_usd,
    percentile_cont(0.9) WITHIN GROUP (ORDER BY cost) AS p90_cost_usd
"""


class MetricsRepository:
    def __init__(self, database_url: str, *, fast_model: str, strong_model: str) -> None:
        self._database_url = database_url
        self._prices = {
            "prices": Jsonb(PRICES_PER_MILLION),
            "fast_model": fast_model,
            "strong_model": strong_model,
        }

    def _parameters(self, scope: MetricsScope) -> dict[str, object]:
        now = datetime.now(UTC)
        return {
            **self._prices,
            "since": now - _WINDOWS[scope.window] if scope.window is not None else None,
            "now": now,
            "provider": scope.provider,
        }

    @asynccontextmanager
    async def _read(self) -> AsyncIterator[AsyncConnection[DictRow]]:
        async with await AsyncConnection[DictRow].connect(
            self._database_url, connect_timeout=5, row_factory=dict_row
        ) as conn:
            await conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            await conn.execute("SET LOCAL statement_timeout = '5s'")
            yield conn

    async def summary(
        self, window: MetricsWindow, provider: MetricsProvider | None
    ) -> MetricsSummary:
        scope = MetricsScope(window=window, provider=provider)
        parameters = self._parameters(scope)
        async with self._read() as conn:
            row = await (
                await conn.execute(
                    f"""
                    WITH calls AS ({_PRICED_CALLS})
                    SELECT {_CALL_TOTALS},
                           count(*) FILTER (WHERE cache_hit) AS hits,
                           count(*) FILTER (WHERE cache_hit)::double precision
                               / nullif(count(*), 0) AS hit_rate,
                           sum(saved_cost) AS estimated_saved_usd,
                           sum(claude_cost) FILTER (WHERE cache_hit) AS estimated_claude_saved_usd,
                           count(*) FILTER (WHERE cache_hit AND saved_cost IS NULL) AS unpriced_hits
                    FROM calls WHERE created_at >= %(since)s AND created_at <= %(now)s
                    """,
                    parameters,
                )
            ).fetchone()
            assert row is not None
            retrieval = await (
                await conn.execute(
                    """
                    SELECT count(*) FILTER (WHERE cache_hit) AS retrieval_hits,
                           count(*) FILTER (WHERE cache_hit)::double precision
                               / nullif(count(*), 0) AS retrieval_hit_rate
                    FROM step_timings WHERE cache_hit IS NOT NULL
                      AND created_at >= %(since)s AND created_at <= %(now)s
                    """,
                    parameters,
                )
            ).fetchone()
            assert retrieval is not None
            costs = await (
                await conn.execute(
                    f"""
                    WITH calls AS NOT MATERIALIZED ({_PRICED_CALLS}), articles AS (
                        SELECT r.id, (r.updated_at AT TIME ZONE 'UTC')::date AS day,
                            CASE WHEN count(c.id) = count(c.actual_cost)
                                 THEN sum(c.actual_cost) END AS cost
                        FROM reviews r JOIN calls c ON c.review_id = r.id AND c.source = 'review'
                        WHERE r.status IN ('waiting_for_editor', 'approved', 'rejected')
                          AND r.updated_at >= %(since)s AND r.updated_at <= %(now)s
                          AND c.created_at <= %(now)s
                        GROUP BY r.id, day
                    )
                    SELECT day, {_ARTICLE_COSTS} FROM articles GROUP BY ROLLUP(day)
                    """,
                    parameters,
                )
            ).fetchall()
            volume = await (
                await conn.execute(
                    """
                    SELECT (r.created_at AT TIME ZONE 'UTC')::date AS day,
                           count(*) AS submitted,
                           count(*) FILTER (WHERE r.status = 'failed') AS failed,
                           avg(r.current_version - 1) AS average_revision_rounds
                    FROM reviews r WHERE r.created_at >= %(since)s AND r.created_at <= %(now)s
                      AND (%(provider)s::text IS NULL OR EXISTS (
                          SELECT 1 FROM llm_calls c
                          WHERE c.review_id = r.id AND c.source = 'review'
                            AND c.provider = %(provider)s AND c.created_at <= %(now)s
                      ))
                    GROUP BY ROLLUP(day)
                    """,
                    parameters,
                )
            ).fetchall()
            queue = await (
                await conn.execute(
                    """
                    SELECT count(*) FILTER (WHERE status = 'queued') AS queued,
                           count(*) FILTER (WHERE status = 'running') AS running,
                           count(*) FILTER (WHERE status = 'revising') AS revising,
                           extract(epoch FROM %(now)s - min(created_at)
                               FILTER (WHERE status = 'queued')) AS oldest_waiting_seconds
                    FROM reviews
                    """,
                    parameters,
                )
            ).fetchone()

        totals = next(item for item in volume if item["day"] is None)
        counts_by_day = {item["day"]: item["submitted"] for item in volume if item["day"]}
        costs_by_day = {item["day"]: item for item in costs if item["day"]}
        days: list[date] = sorted(counts_by_day.keys() | costs_by_day.keys())
        daily = [
            DailyMetrics(
                day=day,
                submitted=counts_by_day.get(day, 0),
                **{key: value for key, value in costs_by_day.get(day, {}).items() if key != "day"},
            )
            for day in days
        ]
        return MetricsSummary(
            window=window,
            provider=provider,
            calls=CallMetrics.model_validate(row),
            cache=CacheMetrics.model_validate({**row, **retrieval}),
            article_costs=ArticleCosts.model_validate(
                next(item for item in costs if item["day"] is None)
            ),
            volume=ReviewVolume(
                submitted=totals["submitted"],
                failed=totals["failed"],
                failure_rate=totals["failed"] / totals["submitted"]
                if totals["submitted"]
                else None,
                average_revision_rounds=totals["average_revision_rounds"],
            ),
            queue=QueueMetrics.model_validate(queue),
            daily=daily,
        )

    async def agents(
        self, window: MetricsWindow, provider: MetricsProvider | None
    ) -> AgentMetricsResponse:
        scope = MetricsScope(window=window, provider=provider)
        parameters = self._parameters(scope)
        async with self._read() as conn:
            agents = await (
                await conn.execute(
                    f"""
                    WITH calls AS ({_PRICED_CALLS})
                    SELECT agent, {_CALL_TOTALS} FROM calls
                    WHERE created_at >= %(since)s AND created_at <= %(now)s
                    GROUP BY agent ORDER BY cost_usd DESC, agent
                    """,
                    parameters,
                )
            ).fetchall()
            steps = await (
                await conn.execute(
                    """
                    SELECT agent, step, count(*) AS runs,
                        percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms) AS latency_p50_ms,
                        percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS latency_p95_ms
                    FROM step_timings
                    WHERE cache_hit IS NULL AND created_at >= %(since)s AND created_at <= %(now)s
                    GROUP BY agent, step ORDER BY agent, step
                    """,
                    parameters,
                )
            ).fetchall()
        return AgentMetricsResponse(
            window=window,
            provider=provider,
            agents=[AgentMetrics.model_validate(item) for item in agents],
            steps=[StepMetrics.model_validate(item) for item in steps],
        )

    async def reviews(
        self, scope: MetricsScope, *, review_id: UUID | None, limit: int, offset: int
    ) -> ReviewMetricsResponse:
        parameters = {
            **self._parameters(scope),
            "review_id": review_id,
            "limit": limit + 1,
            "offset": offset,
        }
        async with self._read() as conn:
            selected = await (
                await conn.execute(
                    """
                    SELECT r.id AS review_id, r.status, r.current_version, r.updated_at
                    FROM reviews r
                    WHERE (
                        r.id = %(review_id)s::uuid OR (
                            %(review_id)s::uuid IS NULL AND r.updated_at >= %(since)s
                            AND r.updated_at <= %(now)s
                            AND (%(provider)s::text IS NULL OR EXISTS (
                                SELECT 1 FROM llm_calls c WHERE c.review_id = r.id
                                  AND c.provider = %(provider)s
                                  AND c.created_at >= %(since)s AND c.created_at <= %(now)s
                            ))
                        )
                    )
                    ORDER BY r.updated_at DESC, r.id DESC LIMIT %(limit)s OFFSET %(offset)s
                    """,
                    parameters,
                )
            ).fetchall()
            result = {
                row["review_id"]: ReviewMetrics.model_validate(row) for row in selected[:limit]
            }
            if result:
                await self._review_breakdowns(conn, parameters, result)
        return ReviewMetricsResponse(
            window=scope.window,
            provider=scope.provider,
            reviews=list(result.values()),
            has_more=len(selected) > limit,
        )

    async def _review_breakdowns(
        self,
        conn: AsyncConnection[DictRow],
        parameters: dict[str, object],
        reviews: dict[UUID, ReviewMetrics],
    ) -> None:
        parameters = {**parameters, "ids": list(reviews)}
        rows = await (
            await conn.execute(
                f"""
                WITH calls AS ({_PRICED_CALLS})
                SELECT review_id, agent, {_CALL_TOTALS}
                FROM calls WHERE review_id = ANY(%(ids)s)
                  AND (%(since)s::timestamptz IS NULL OR created_at >= %(since)s)
                  AND created_at <= %(now)s
                GROUP BY GROUPING SETS ((review_id), (review_id, agent))
                ORDER BY cost_usd DESC, agent
                """,
                parameters,
            )
        ).fetchall()
        for row in rows:
            review = reviews[row["review_id"]]
            if row["agent"] is None:
                review.calls = CallMetrics.model_validate(row)
            else:
                review.agents.append(AgentMetrics.model_validate(row))
        activity = await (
            await conn.execute(
                """
                WITH measurements AS (
                    SELECT review_id, version, created_at, latency_ms FROM llm_calls
                    WHERE source = 'review' AND review_id = ANY(%(ids)s)
                    UNION ALL
                    SELECT review_id, version, created_at, latency_ms FROM step_timings
                    WHERE source = 'review' AND cache_hit IS NULL AND review_id = ANY(%(ids)s)
                ), spans AS (
                    SELECT review_id, version,
                        max(created_at)
                        - min(created_at - latency_ms * interval '1 millisecond') AS duration
                    FROM measurements
                    WHERE (%(since)s::timestamptz IS NULL OR created_at >= %(since)s)
                      AND created_at <= %(now)s
                    GROUP BY review_id, version
                )
                SELECT review_id, extract(epoch FROM sum(duration)) * 1000 AS activity_ms
                FROM spans GROUP BY review_id
                """,
                parameters,
            )
        ).fetchall()
        for row in activity:
            reviews[row["review_id"]].review_activity_ms = float(row["activity_ms"])
