import asyncio
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg import AsyncConnection
from pydantic import SecretStr

from app.agents.revise import RevisionAnswer
from app.main import create_app
from app.memory.findings import ReviewFinding
from app.memory.learn import SignalAction
from app.models.editor_decision import SendBackDecision
from app.security.workspaces import hash_password
from app.storage.editor_accounts import EditorAccounts
from app.storage.reviews import ReviewRepository
from tests.support.api import by_agent, make_settings
from tests.support.fakes import FakeAnswer, FakeCall, FakeLLM
from tests.support.worker_client import client_with_worker

pytestmark = pytest.mark.integration

DRAFT = "The tests was late. The report were short."


async def signals(database_url: str) -> list[tuple[object, ...]]:
    async with await AsyncConnection.connect(database_url) as conn:
        cursor = await conn.execute(
            """
            SELECT finding_ref, action, category, place, quote, reason, version
            FROM editor_signals ORDER BY id
            """
        )
        return await cursor.fetchall()


async def wait_for_editor(client: TestClient, review_id: str, version: int) -> None:
    async with asyncio.timeout(10):
        while True:
            detail = client.get(f"/reviews/{review_id}").json()
            assert detail["status"] != "failed"
            if detail["status"] == "waiting_for_editor" and detail["current_version"] == version:
                return
            await asyncio.sleep(0.02)


async def test_dismiss_undo_keep_and_send_back(database_url: str, tmp_path: Path) -> None:
    revision_prompts: list[str] = []

    async def respond(call: FakeCall) -> FakeAnswer:
        if call.schema is RevisionAnswer:
            revision_prompts.append(call.prompt)
            return {"replacements": [{"sentence_id": 1, "text": "The report was short."}]}
        if "grammar, spelling and punctuation" in call.prompt:
            return {
                "score": 80,
                "summary": "Two errors.",
                "issues": [
                    {"type": "grammar", "text": old, "issue": "Agreement.", "suggestion": new}
                    for old, new in (("tests was", "tests were"), ("report were", "report was"))
                    if old in call.prompt
                ],
            }
        if call.schema is not None and "rule_id" in str(call.schema.model_json_schema()):
            return {"score": 100, "summary": "No issues.", "issues": []}
        return await by_agent(call)

    with client_with_worker(
        FakeLLM(responder=respond), database_url=database_url, corpus_path=tmp_path / "missing"
    ) as client:
        review_id = client.post("/reviews", json={"article": DRAFT}).json()["id"]
        base = f"/reviews/{review_id}/findings"
        dismiss = f"{base}/grammar:0/dismiss"
        await wait_for_editor(client, review_id, 1)

        assert client.get(f"{base}/memory").json() == {
            "available": True,
            "dismissed": [],
            "grouped": [],
        }
        assert client.post(dismiss, json={"version": 2}).status_code == 409
        assert client.post(dismiss, json={"version": 1, "reason": "x"}).status_code == 422
        assert client.post(dismiss, json={"version": 1, "quote": "x"}).status_code == 422
        assert client.post(f"{base}/grammar:9/dismiss", json={"version": 1}).status_code == 404
        assert client.post(f"{base}/claim:c1/dismiss", json={"version": 1}).status_code == 422

        assert client.delete(dismiss, params={"version": 1}).status_code == 204  # Nothing to undo
        body = {"version": 1, "reason": "house_exception"}
        for _ in range(2):  # A repeated click is saved once
            assert client.post(dismiss, json=body).status_code == 204
        assert client.delete(dismiss, params={"version": 1}).status_code == 204
        assert client.get(f"{base}/memory").json()["dismissed"] == []

        # With every finding dismissed there is nothing to revise.
        decision = f"/reviews/{review_id}/decision"
        send_back = {"action": "send_back", "editor_name": "Dana", "notes": "Fix it."}
        second = f"{base}/grammar:1/dismiss"
        client.post(dismiss, json=body)
        client.post(second, json={"version": 1})
        assert client.post(decision, json=send_back).status_code == 422
        client.delete(second, params={"version": 1})

        assert client.post(decision, json=send_back).status_code == 202
        assert client.post(second, json={"version": 1}).status_code == 409
        await wait_for_editor(client, review_id, 2)
        detail = client.get(f"/reviews/{review_id}").json()
        assert detail["version"]["text"] == "The tests was late. The report was short."
        # Dismissals belong to one draft version.
        assert client.get(f"{base}/memory").json()["dismissed"] == []
        assert client.post(f"{base}/grammar:0/keep", json={"version": 2}).status_code == 204
        assert client.post(f"{base}/grammar:0/restore", json={"version": 2}).status_code == 204

    [prompt] = revision_prompts
    assert "report were" in prompt and "tests was" not in prompt
    dismissed = ("grammar:0", "dismissed", "agreement", "body", "tests was", "house_exception", 1)
    assert await signals(database_url) == [
        dismissed,
        ("grammar:0", "undone", "agreement", "body", "tests was", None, 1),
        dismissed,
        ("grammar:1", "dismissed", "agreement", "body", "report were", None, 1),
        ("grammar:1", "undone", "agreement", "body", "report were", None, 1),
        ("grammar:1", "kept", "agreement", "body", "report were", None, 1),
        ("grammar:0", "kept", "agreement", "body", "tests was", None, 2),
        ("grammar:0", "restored", "agreement", "body", "tests was", None, 2),
    ]


async def test_demo_signals_belong_to_signed_in_editors_only(database_url: str) -> None:
    password = "synthetic editor password"
    settings = make_settings().model_copy(
        update={
            "database_url": SecretStr(database_url),
            "demo_mode": True,
            "admin_logins_per_minute": 30,
            "admin_password_hash": SecretStr(hash_password("test administrator")),
        }
    )
    with TestClient(
        create_app(settings, FakeLLM(responder=by_agent)), base_url="https://testserver"
    ) as client:
        accounts = EditorAccounts(database_url)
        token = await accounts.link("first@example.test", invite=True)
        assert token is not None and await accounts.set_password(token, hash_password(password))

        sample = client.get("/reviews").json()[0]["id"]
        base = f"/reviews/{sample}/findings"
        unavailable = {"available": False, "dismissed": [], "grouped": []}
        assert client.get(f"{base}/memory").json() == unavailable
        assert client.post(f"{base}/style:0/dismiss", json={"version": 1}).status_code == 403

        login = {"email": "first@example.test", "password": password}
        assert client.post("/editor/login", json=login).is_success
        assert client.get(f"{base}/memory").status_code == 404  # Another workspace
        assert client.post(f"{base}/style:0/dismiss", json={"version": 1}).status_code == 404
        created = client.post("/reviews", json={"article": DRAFT}).json()["id"]
        assert client.get(f"/reviews/{created}/findings/memory").json()["available"] is True

        assert client.post("/workspace/admin", json={"password": "test administrator"}).is_success
        assert client.get(f"/reviews/{created}/findings/memory").json() == unavailable
        assert client.post(f"{base}/style:0/dismiss", json={"version": 1}).status_code == 403
    assert await signals(database_url) == []


@pytest.mark.parametrize("demo_mode", [False, True])
async def test_kept_signal_is_not_saved_for_the_demo_admin(
    database_url: str, demo_mode: bool
) -> None:
    repository = ReviewRepository(database_url, demo_mode=demo_mode)
    await repository.initialize()
    job = await repository.create_review(DRAFT)
    assert await repository.transition(job.id, expected="queued", status="waiting_for_editor")
    send_back = SendBackDecision(action="send_back", editor_name="Dana", notes="Fix it.")
    assert await repository.record_decision(job.id, 1, send_back) is not None
    finding = ReviewFinding("grammar:0", "grammar", "agreement", "body", "tests was")
    await repository.save_revision(job.id, 1, "The tests were late.", [finding])
    assert len(await signals(database_url)) == (0 if demo_mode else 1)


async def test_editors_do_not_see_each_other_and_deletion_clears_signals(
    database_url: str,
) -> None:
    repository = ReviewRepository(database_url)
    await repository.initialize()
    job = await repository.create_review(DRAFT)
    finding = ReviewFinding("grammar:0", "grammar", "agreement", "body", "tests was")
    editor = uuid4()
    async with await AsyncConnection.connect(database_url) as conn:
        await conn.execute(
            "INSERT INTO editor_accounts (id, email) VALUES (%s, 'one@example.test')", (editor,)
        )

    async def dismiss(owner: UUID | None) -> bool:
        return await repository.memory.record(
            "dismissed", finding, review_id=job.id, version=1, editor=owner
        )

    assert not await dismiss(editor)  # Still queued
    assert await repository.transition(job.id, expected="queued", status="waiting_for_editor")
    assert await dismiss(editor)
    assert await repository.memory.dismissed_by(job.id, 1, editor) == {"grammar:0"}
    assert await repository.memory.dismissed_by(job.id, 1, None) == frozenset()

    async with await AsyncConnection.connect(database_url) as conn:
        await conn.execute("DELETE FROM editor_accounts WHERE id = %s", (editor,))
    assert await signals(database_url) == []


async def test_habit_turns_on_off_and_fades_for_one_editor(database_url: str) -> None:
    repository = ReviewRepository(database_url)
    await repository.initialize()
    await repository.initialize()  # The schema, including the changed check, can run again
    finding = ReviewFinding("style:0", "style", "STYLE-012", "headline", "higher trust")
    editor = uuid4()
    async with await AsyncConnection.connect(database_url) as conn:
        await conn.execute(
            "INSERT INTO editor_accounts (id, email) VALUES (%s, 'one@example.test')", (editor,)
        )

    async def signal(action: SignalAction, owner: UUID | None = None) -> None:
        job = await repository.create_review(DRAFT)
        assert await repository.transition(job.id, expected="queued", status="waiting_for_editor")
        assert await repository.memory.record(
            action, finding, review_id=job.id, version=1, editor=owner
        )

    # Three reviews at once: whichever saves last must count all three.
    await asyncio.gather(*(signal("dismissed") for _ in range(3)))
    [habit] = await repository.memory.habits(None)
    assert (habit.key.category, habit.key.place) == ("STYLE-012", "headline")
    assert (habit.dismissed, habit.total, habit.reviews) == (3, 3, 3)
    assert await repository.memory.habits(editor) == []
    await signal("dismissed", editor)
    assert await repository.memory.habits(editor) == []

    async def started() -> object:
        async with await AsyncConnection.connect(database_url) as conn:
            cursor = await conn.execute("SELECT turned_on_at FROM editor_preferences WHERE active")
            [row] = await cursor.fetchall()
            return row[0]

    first_start = await started()
    await signal("dismissed")
    assert await started() == first_start
    await signal("restored")
    assert len(await repository.memory.habits(None)) == 1  # 4 of 5
    await signal("kept")
    assert await repository.memory.habits(None) == []  # 4 of 6

    for _ in range(4):
        await signal("dismissed")
    assert len(await repository.memory.habits(None)) == 1  # 8 of 10
    assert await started() != first_start

    async with await AsyncConnection.connect(database_url) as conn:
        await conn.execute("UPDATE editor_preferences SET fades_at = now() - interval '1 second'")
    assert await repository.memory.habits(None) == []
