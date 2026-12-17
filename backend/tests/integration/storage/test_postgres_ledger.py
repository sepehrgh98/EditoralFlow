"""Persist the HTTP and worker measurements in an isolated Postgres test schema."""

import asyncio
from uuid import UUID

import pytest
from psycopg import AsyncConnection

from tests.support.api import by_agent
from tests.support.fakes import FakeAnswer, FakeCall, FakeLLM
from tests.support.worker_client import client_with_worker

pytestmark = pytest.mark.integration


async def test_service_records_calls_and_step_timings(database_url: str) -> None:
    async def respond(call: FakeCall) -> FakeAnswer:
        if call.method == "generate_with_tools":
            return "private assistant answer"
        return await by_agent(call)

    llm = FakeLLM(responder=respond)
    with client_with_worker(llm, database_url=database_url, corpus_path="missing") as client:
        article = "Their private draft."
        assert client.post("/review", json={"article": article}).status_code == 200
        job = client.post("/reviews", json={"article": article})
        assert job.status_code == 202
        location = job.headers["Location"]
        async with asyncio.timeout(10):
            while (detail := client.get(location).json())["status"] != "waiting_for_editor":
                assert detail["status"] != "failed"
                await asyncio.sleep(0.02)
        answer = client.post(location + "/assistant", json={"question": "private question"})
        assert answer.status_code == 200

    review_id = UUID(detail["id"])
    async with await AsyncConnection.connect(database_url) as conn:
        calls = await (
            await conn.execute("SELECT row_to_json(llm_calls) FROM llm_calls ORDER BY id")
        ).fetchall()
        timings = await (
            await conn.execute("SELECT row_to_json(step_timings) FROM step_timings ORDER BY id")
        ).fetchall()
    rows = [row for (row,) in calls]
    assert rows and all(row["ok"] and row["cost_usd"] == 0 for row in rows)
    assert {row["agent"] for row in rows if row["source"] == "quick_check"} == {"grammar", "style"}
    assert {
        row["agent"]
        for row in rows
        if row["source"] == "review" and row["review_id"] == str(review_id) and row["version"] == 1
    } == {"grammar", "style_guide", "finding_critic", "editor_in_chief"}
    [assistant] = [row for row in rows if row["source"] == "assistant"]
    assert assistant["review_id"] == str(review_id) and assistant["version"] == 1
    assert all(row["review_id"] is None for row in rows if row["source"] == "quick_check")
    assert any(
        row["step"] == "retrieval" and row["review_id"] == str(review_id) for (row,) in timings
    )
    assert "private" not in repr((calls, timings))
