"""Postgres-backed demo admission controls."""

import hmac
import logging
from dataclasses import dataclass
from math import ceil
from uuid import UUID

from psycopg import AsyncConnection, Error

from app.core.config import Settings
from app.security.audit import append_event

logger = logging.getLogger(__name__)


@dataclass
class LimitHit(Exception):
    reason: str
    message: str
    retry_after: int | None = None


class DemoLimits:
    def __init__(self, settings: Settings) -> None:
        assert settings.database_url is not None
        self.settings = settings
        self._url = settings.database_url.get_secret_value()

    async def _reserve(self, bucket: str, windows: tuple[tuple[int, int], ...]) -> None:
        async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
            await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 13))", (bucket,))
            waits = []
            for seconds, cap in windows:
                cursor = await conn.execute(
                    """
                    SELECT GREATEST(1, extract(epoch FROM at + make_interval(secs => %s)
                        - statement_timestamp()))
                    FROM demo_requests
                    WHERE bucket = %s AND at > statement_timestamp() - make_interval(secs => %s)
                    ORDER BY at DESC OFFSET %s LIMIT 1
                    """,
                    (seconds, bucket, seconds, cap - 1),
                )
                row = await cursor.fetchone()
                if row is not None:
                    waits.append(ceil(row[0]))
            if waits:
                raise LimitHit(
                    "rate", "You’ve reached the request limit. Try again later.", max(waits)
                )
            await conn.execute("INSERT INTO demo_requests (bucket) VALUES (%s)", (bucket,))

    async def write(self, peer: str, *, login: bool) -> None:
        async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
            cursor = await conn.execute("SELECT secret FROM demo_limit_key WHERE singleton")
            row = await cursor.fetchone()
            assert row is not None
        key = hmac.digest(row[0].bytes, peer.encode(), "sha256").hex()
        await self._reserve(f"ip:{key}", ((60, self.settings.ip_writes_per_minute),))
        if login:
            await self._reserve(f"login:{key}", ((60, self.settings.admin_logins_per_minute),))

    async def connector(self, editor_id: UUID) -> None:
        try:
            await self._reserve(
                f"connector:{editor_id}", ((60, self.settings.demo_connector_calls_per_minute),)
            )
        except LimitHit as hit:
            limit = LimitHit(
                "connector_rate", "Connector call limit reached. Try again later.", hit.retry_after
            )
            raise limit from None

    async def budget(self) -> None:
        async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
            cursor = await conn.execute(
                """
                WITH boundaries AS (
                    SELECT
                        date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' AS day,
                        date_trunc('month', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC' AS month
                )
                SELECT COALESCE(sum(cost_usd) FILTER (WHERE created_at >= day), 0),
                       COALESCE(sum(cost_usd), 0),
                       extract(epoch FROM day + interval '24 hours' - now()),
                       extract(epoch FROM ((month AT TIME ZONE 'UTC') + interval '1 month')
                           AT TIME ZONE 'UTC' - now())
                FROM boundaries LEFT JOIN llm_calls ON created_at >= month AND NOT cache_hit
                GROUP BY day, month
                """
            )
            row = await cursor.fetchone()
        assert row is not None
        day, month, day_wait, month_wait = row
        waits = []
        if day >= self.settings.daily_budget_usd:
            waits.append(ceil(day_wait))
        if month >= self.settings.monthly_budget_usd:
            waits.append(ceil(month_wait))
        if waits:
            raise LimitHit(
                "budget",
                "The demo’s model budget is used up. You can still open and decide on samples.",
                max(1, *waits),
            )

    def draft_size(self, article: str) -> None:
        maximum = self.settings.demo_max_draft_words
        if len(article.split()) > maximum:
            raise LimitHit("draft_size", f"Demo drafts must be {maximum:,} words or fewer.")

    async def review(self, workspace: UUID | None, article: str) -> None:
        self.draft_size(article)
        await self.budget()
        await self._reserve(
            f"review:{workspace}",
            (
                (3600, self.settings.demo_reviews_per_hour),
                (86400, self.settings.demo_reviews_per_day),
            ),
        )

    async def assistant(self, workspace: UUID | None, review_id: UUID) -> None:
        await self.budget()
        await self._reserve(
            f"assistant:{workspace}:{review_id}",
            ((self.settings.workspace_ttl_days * 86400, self.settings.demo_questions_per_review),),
        )

    async def record_hit(self, hit: LimitHit) -> None:
        try:
            async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
                await append_event(conn, "limit_hit", details={"reason": hit.reason})
        except Error:
            logger.exception("Could not record the demo limit event")
