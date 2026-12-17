import hashlib

import pytest
from fastapi.testclient import TestClient
from psycopg import AsyncConnection
from pydantic import SecretStr

from app.api.workspace import ADMIN_COOKIE, WORKSPACE_COOKIE
from app.main import create_app
from app.storage.workspaces import WorkspaceRepository
from tests.support.api import make_settings
from tests.support.fakes import FakeLLM

pytestmark = pytest.mark.integration


async def test_two_workspaces_and_admin_have_distinct_access(database_url: str) -> None:
    password = "synthetic-test-password"
    salt = b"a synthetic salt"
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32).hex()
    settings = make_settings().model_copy(
        update={
            "database_url": SecretStr(database_url),
            "demo_mode": True,
            "admin_password_hash": SecretStr(f"{salt.hex()}${digest}"),
        }
    )
    llm = FakeLLM()
    with TestClient(create_app(settings, llm), base_url="https://testserver") as client:
        first = client.get("/reviews")
        assert first.status_code == 200
        assert "HttpOnly" in first.headers["set-cookie"]
        assert "Secure" in first.headers["set-cookie"]
        first_ids = {row["id"] for row in first.json()}
        assert len(first_ids) == 2
        first_id = next(iter(first_ids))
        sample = client.get(f"/reviews/{first_id}").json()
        assert sample["status"] == "waiting_for_editor"
        assert sample["results"]["grammar_result"]["issues"]
        first_cookie = client.cookies[WORKSPACE_COOKIE]
        assert (
            client.post("/reviews", json={"article": "A private visitor draft."}).status_code == 403
        )
        assert client.post("/review", json={"article": "A quick check."}).status_code == 403
        assert (
            client.post(
                f"/reviews/{first_id}/assistant", json={"question": "What changed?"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/reviews/{first_id}/decision",
                json={"editor_name": "Guest", "action": "send_back", "notes": "Fix it."},
            ).status_code
            == 403
        )

        client.cookies.clear()
        second = client.get("/reviews").json()
        assert len(second) == 2
        second_ids = {row["id"] for row in second}
        assert first_ids.isdisjoint(second_ids)
        assert client.get(f"/reviews/{first_id}").status_code == 404
        assert client.get(f"/reviews/{first_id}/assistant").status_code == 404
        body = {"editor_name": "Editor", "action": "approve"}
        assert client.post(f"/reviews/{first_id}/decision", json=body).status_code == 404
        assert client.get(f"/metrics/reviews?review_id={first_id}").status_code == 404
        assert client.get("/metrics/summary").status_code == 403
        assert client.get("/audit").status_code == 403
        assert client.post("/mcp").status_code == 401
        assert client.post("/workspace/admin", json={"password": "wrong"}).status_code == 401
        assert client.post("/workspace/admin", json={"password": password}).status_code == 200
        admin_cookie = client.cookies[ADMIN_COOKIE]
        assert first_ids | second_ids == {row["id"] for row in client.get("/reviews").json()}
        assert client.get("/metrics/summary").status_code == 200
        log = client.get("/audit", params={"action": "admin_login"}).json()
        assert [row["actor"] for row in log] == ["admin"]
        assert client.delete("/workspace/admin").status_code == 200
        assert (
            client.get("/audit", headers={"Cookie": f"{ADMIN_COOKIE}={admin_cookie}"}).status_code
            == 403
        )

        client.cookies.clear()
        client.cookies.set(WORKSPACE_COOKIE, first_cookie)
        assert client.post(f"/reviews/{first_id}/decision", json=body).status_code == 202
        assert not llm.calls

    async with await AsyncConnection.connect(database_url) as conn:
        await conn.execute(
            "UPDATE workspaces SET expires_at = now() "
            "WHERE id = (SELECT workspace_id FROM reviews WHERE id = %s)",
            (first_id,),
        )
    await WorkspaceRepository(database_url, 7).expire()
    async with await AsyncConnection.connect(database_url) as conn:
        reviews = await conn.execute("SELECT id FROM reviews")
        assert {str(row[0]) for row in await reviews.fetchall()} == second_ids
        checkpoints = await conn.execute("SELECT DISTINCT thread_id FROM checkpoints")
        assert {row[0] for row in await checkpoints.fetchall()} == second_ids
