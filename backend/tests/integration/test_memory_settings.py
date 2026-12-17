"""Exercise the settings API with the same review and assistant stores as the worker."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg import AsyncConnection
from pydantic import SecretStr

from app.main import create_app
from app.security.workspaces import hash_password
from app.storage.reviews import ReviewRepository
from tests.fakes import FakeLLM
from tests.integration.test_demo_limits import demo_settings
from tests.integration.test_memory_grouping import HABIT
from tests.integration.test_precedent_hints import add_workspace, approve_as
from tests.test_api import client_with
from tests.test_assistant import tool_call

pytestmark = pytest.mark.integration


async def test_pause_resume_and_delete_preserve_review_choices(database_url: str) -> None:
    repo = ReviewRepository(database_url)
    await repo.initialize()
    memory = repo.memory
    first = await approve_as(repo, None)
    with client_with(FakeLLM(), database_url=database_url) as client:
        for i in range(3):
            job = await repo.create_review("higher")
            assert await repo.transition(job.id, expected="queued", status="waiting_for_editor")
            assert await memory.record("dismissed", HABIT, review_id=job.id, version=1, editor=None)
            if i == 0:
                # Simulate a database from before inactive habits were stored.
                async with await AsyncConnection.connect(database_url) as conn:
                    await conn.execute("DELETE FROM editor_preferences WHERE NOT active")
                await repo.initialize()
            habit = client.get("/memory").json()["habits"][0]
            assert habit["active"] == (i == 2)
        current = await repo.create_review("higher")
        assert await repo.transition(current.id, expected="queued", status="waiting_for_editor")
        assert await memory.group(current.id, 1, [HABIT], demo_mode=False) == {HABIT.ref}
        assert client.get("/memory").json()["habits"][0]["last_used_at"]
        assert client.post("/memory/pause", json={"paused": True}).status_code == 204
        assert not await memory.grouped_refs(None)
        assert not await memory.set_aside(current.id, 1)
        assert not await memory.habits(None)
        assert not await memory.precedents(None, excluding=uuid4())
        await approve_as(repo, None)
        assert await memory.record("dismissed", HABIT, review_id=current.id, version=1, editor=None)
        assert await memory.dismissed_by(current.id, 1, None) == {HABIT.ref}
        assert client.post("/memory/pause", json={"paused": False}).is_success
        data = client.get("/memory").json()
        assert len(data["overrides"]) == 1 and data["habits"][0]["total"] == 3
        assert len(await memory.habits(None)) == 1
        oid = data["overrides"][0]["id"]
        assert not await memory.remove(uuid4(), "overrides", oid)
        assert client.delete(f"/memory/overrides/{oid}").is_success
        assert len(await repo.list_decisions(first)) == 1
        assert client.delete("/memory").is_success
        await repo.initialize()
        assert client.get("/memory").json() == dict(paused=False, saved=[], habits=[], overrides=[])
        assert await memory.dismissed_by(current.id, 1, None) == {HABIT.ref}
    async with await AsyncConnection.connect(database_url) as conn:
        events = await conn.execute(
            "SELECT action,details FROM audit_events WHERE action LIKE 'memory_%' ORDER BY id"
        )
        assert await events.fetchall() == [
            (a, {})
            for a in ("memory_paused", "memory_resumed", "memory_forgotten", "memory_deleted")
        ]
        assert await (await conn.execute("SELECT count(*) FROM editor_signals")).fetchone() == (0,)


async def test_saved_preferences_pause_forget_and_clear(database_url: str) -> None:
    repo = ReviewRepository(database_url)
    await repo.initialize()
    job = await repo.create_review("A draft.")
    path = f"/reviews/{job.id}/assistant"
    quote = "Always answer briefly"
    proposal = {"tool_calls": [tool_call("suggest_preference", "p", quote=quote)]}
    llm = FakeLLM([proposal, "Paused.", "Resumed.", proposal])
    with client_with(llm, database_url=database_url) as client:
        first = client.post(path, json={"question": quote}).json()["id"]
        assert client.post(f"{path}/preferences/{first}/remember").is_success
        assert client.post("/memory/pause", json={"paused": True}).is_success
        assert not client.post(path, json={"question": "Why?"}).json()["response"]["memory_note"]
        assert all(t.name != "suggest_preference" for t in llm.calls[-1].tools)
        assert client.post(f"{path}/preferences/{first}/remember").status_code == 403
        assert client.get("/memory").json()["saved"][0]["last_used_at"] is None
        assert client.post("/memory/pause", json={"paused": False}).is_success
        assert (
            client.post(path, json={"question": "Why?"}).json()["response"]["memory_note"]
            == "1 saved"
        )
        assert client.get("/memory").json()["saved"][0]["last_used_at"]
        assert not await repo.memory.remove(uuid4(), "saved", first)
        assert client.delete(f"/memory/saved/{first}").is_success
        assert not client.get("/memory").json()["saved"]
        second = client.post(path, json={"question": quote}).json()["id"]
        assert client.post(f"{path}/preferences/{second}/remember").is_success
        assert client.delete("/memory").is_success
        assert not client.get("/memory").json()["saved"]
        history = client.get(path).json()
        assert history[0]["question"] == quote and all(not m["preference"] for m in history)


async def test_private_settings_and_admin_counts(database_url: str) -> None:
    settings = demo_settings(
        database_url, admin_password_hash=SecretStr(hash_password("admin test"))
    )
    with TestClient(create_app(settings, FakeLLM()), base_url="https://testserver") as client:
        repo = ReviewRepository(database_url, demo_mode=True)
        one = await add_workspace(database_url, account=True)
        two = await add_workspace(database_url, account=True)
        await approve_as(repo, one)
        await approve_as(repo, two)
        await repo.memory.clear(one.editor_id)
        assert len(await repo.memory.precedents(two.editor_id, excluding=uuid4())) == 1
        assert client.get("/memory/counts").status_code == 403
        for admin in (False, True):
            if admin:
                assert client.post("/workspace/admin", json={"password": "admin test"}).is_success
            assert client.get("/memory").status_code == 403
            assert client.post("/memory/pause", json={"paused": True}).status_code == 403
            assert client.delete("/memory").status_code == 403
        assert client.get("/memory/counts").json() == dict(habits=0, saved=0, overrides=1)
