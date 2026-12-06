"""Best-effort Postgres storage for versioned, expiring cache entries."""

import hashlib
import json
import logging
from pathlib import Path
from typing import Literal, LiteralString, cast

from psycopg import AsyncConnection, Error, sql
from psycopg.types.json import Jsonb

logger = logging.getLogger(__name__)
_SCHEMA_PATH = Path(__file__).with_name("schema.sql")
_SCHEMA_LOCK = 46994

type CacheTable = Literal["retrieval_cache", "verdict_cache"]


def normalized_text(text: str) -> str:
    """Normalize whitespace while preserving wording, punctuation and case."""
    return " ".join(text.split())


def cache_key(*parts: object) -> str:
    payload = json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class PostgresCache:
    def __init__(self, database_url: str) -> None:
        self._database_url = database_url

    async def initialize(self) -> None:
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            await conn.execute("SELECT pg_advisory_xact_lock(%s)", (_SCHEMA_LOCK,))
            await conn.execute(
                sql.SQL(cast(LiteralString, _SCHEMA_PATH.read_text(encoding="utf-8")))
            )

    async def get(self, table: CacheTable, key: str) -> object | None:
        try:
            async with await AsyncConnection.connect(self._database_url, connect_timeout=2) as conn:
                await conn.execute("SET LOCAL statement_timeout = '2s'")
                cursor = await conn.execute(
                    sql.SQL("SELECT value FROM {} WHERE key = %s AND expires_at > now()").format(
                        sql.Identifier(table)
                    ),
                    (key,),
                )
                row = await cursor.fetchone()
                return row[0] if row is not None else None
        except (Error, OSError) as exc:
            logger.warning("Cache lookup unavailable: %s", type(exc).__name__)
            return None

    async def put(self, table: CacheTable, key: str, value: object, ttl_seconds: int) -> None:
        try:
            async with await AsyncConnection.connect(self._database_url, connect_timeout=2) as conn:
                await conn.execute("SET LOCAL statement_timeout = '2s'")
                relation = sql.Identifier(table)
                await conn.execute(
                    sql.SQL(
                        """
                        INSERT INTO {table} (key, value, expires_at)
                        VALUES (%s, %s, now() + make_interval(secs => %s))
                        ON CONFLICT (key) DO UPDATE SET
                            value = EXCLUDED.value, expires_at = EXCLUDED.expires_at
                        WHERE {table}.expires_at <= now()
                        """
                    ).format(table=relation),
                    (key, Jsonb(value), ttl_seconds),
                )
                await conn.execute(
                    sql.SQL(
                        """
                        DELETE FROM {table} WHERE key IN (
                            SELECT key FROM {table} WHERE expires_at <= now()
                            ORDER BY expires_at LIMIT 100 FOR UPDATE SKIP LOCKED
                        )
                        """
                    ).format(table=relation)
                )
        except (Error, OSError) as exc:
            logger.warning("Cache write unavailable: %s", type(exc).__name__)
