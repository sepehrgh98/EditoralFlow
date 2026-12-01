import asyncio
import os
from collections.abc import AsyncIterator
from uuid import uuid4

import pytest
from psycopg import AsyncConnection, DataError, sql
from psycopg.conninfo import make_conninfo
from psycopg.errors import ForeignKeyViolation

from app.storage.reviews import ReviewRepository
from tests.fakes import FakeLLM
from tests.test_api import by_agent, client_with

pytestmark = pytest.mark.integration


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


async def test_startup_creates_tables_and_quick_mode_does_not_save_a_job(
    database_url: str,
) -> None:
    with client_with(FakeLLM(responder=by_agent), database_url=database_url) as client:
        response = client.post("/review", json={"article": "A quick draft."})

    assert response.status_code == 200
    assert set(response.json()) == {"grammar_result", "style_result"}
    async with await AsyncConnection.connect(database_url) as conn:
        for table in ("reviews", "review_versions", "editor_decisions"):
            cursor = await conn.execute(
                sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
            )
            assert await cursor.fetchone() == (0,)


async def test_initialization_is_repeatable_and_job_and_version_persist(
    database_url: str,
) -> None:
    repository = ReviewRepository(database_url)
    await asyncio.gather(repository.initialize(), repository.initialize())

    draft = "First draft.\n\nKeep its formatting."
    job = await repository.create_review(draft)

    reopened = ReviewRepository(database_url)
    await reopened.initialize()
    assert await reopened.get_review(job.id) == job
    assert await reopened.get_review(uuid4()) is None
    assert job.status == "queued"
    assert job.current_version == 1
    assert job.created_at.tzinfo is not None
    [version] = await reopened.list_versions(job.id)
    assert (version.review_id, version.version, version.text, version.created_by) == (
        job.id,
        1,
        draft,
        "writer",
    )


async def test_failed_version_write_rolls_back_job(database_url: str) -> None:
    repository = ReviewRepository(database_url)
    await repository.initialize()

    with pytest.raises(DataError):
        await repository.create_review("Postgres text cannot contain a NUL byte.\x00")

    async with await AsyncConnection.connect(database_url) as conn:
        cursor = await conn.execute("SELECT count(*) FROM reviews")
        assert await cursor.fetchone() == (0,)


async def test_decision_must_reference_an_existing_version(database_url: str) -> None:
    repository = ReviewRepository(database_url)
    await repository.initialize()
    job = await repository.create_review("Version one.")

    with pytest.raises(ForeignKeyViolation):
        async with await AsyncConnection.connect(database_url) as conn:
            await conn.execute(
                """
                INSERT INTO editor_decisions (review_id, version, action, editor_name)
                VALUES (%s, 2, 'approve', 'Editor')
                """,
                (job.id,),
            )
