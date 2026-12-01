"""Initialize the durable LangGraph checkpointer for editorial jobs."""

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
        await conn.execute("SELECT pg_advisory_lock(%s)", (_CHECKPOINT_SCHEMA_LOCK,))
        try:
            await saver.setup()
        finally:
            await conn.execute("SELECT pg_advisory_unlock(%s)", (_CHECKPOINT_SCHEMA_LOCK,))
        yield saver
