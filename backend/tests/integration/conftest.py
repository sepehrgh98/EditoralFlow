import os
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from psycopg import AsyncConnection, sql
from psycopg.conninfo import make_conninfo


@pytest.fixture
async def database_url() -> AsyncIterator[str]:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.fail("Set TEST_DATABASE_URL to a Postgres test database.")
    schema = sql.Identifier(f"review_test_{uuid4().hex}")
    async with await AsyncConnection.connect(url) as conn:
        await conn.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
    try:
        yield make_conninfo(url, options=f"-csearch_path={schema.as_string(None)}")
    finally:
        async with await AsyncConnection.connect(url) as conn:
            await conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
