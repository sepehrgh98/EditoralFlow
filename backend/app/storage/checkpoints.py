"""Initialize the durable LangGraph checkpointer for editorial jobs."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from psycopg import AsyncConnection
from psycopg.rows import DictRow, dict_row

_CHECKPOINT_SCHEMA_LOCK = 46992


@asynccontextmanager
async def open_review_checkpointer(database_url: str) -> AsyncIterator[AsyncPostgresSaver]:
    async with await AsyncConnection[DictRow].connect(
        database_url, autocommit=True, prepare_threshold=0, row_factory=dict_row, connect_timeout=5
    ) as conn:
        saver = AsyncPostgresSaver(conn)
        # Checkpointer setup uses concurrent indexes. Waiting in a SQL statement
        # would leave a transaction active that the index build may wait on.
        while True:
            cursor = await conn.execute(
                "SELECT pg_try_advisory_lock(%s) AS acquired", (_CHECKPOINT_SCHEMA_LOCK,)
            )
            row = await cursor.fetchone()
            if row is not None and row["acquired"]:
                break
            await asyncio.sleep(0.05)
        try:
            await saver.setup()
        finally:
            await conn.execute("SELECT pg_advisory_unlock(%s)", (_CHECKPOINT_SCHEMA_LOCK,))
        yield saver
