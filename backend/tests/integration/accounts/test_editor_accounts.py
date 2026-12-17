from email.message import EmailMessage
from typing import Self
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from psycopg import AsyncConnection
from pydantic import SecretStr

from app.api.editor_accounts import EDITOR_COOKIE
from app.main import create_app
from app.security.workspaces import hash_password
from app.services import editor_mail
from app.storage.editor_accounts import EditorAccounts
from app.storage.reviews import ReviewRepository
from tests.support.api import make_settings
from tests.support.fakes import FakeLLM

pytestmark = pytest.mark.integration


async def test_editor_invite_password_reset_and_disable(
    database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    mail: list[EmailMessage] = []

    class LocalMailbox:
        def __init__(self, host: str, port: int, *, timeout: int) -> None:
            assert host == "mailbox.test"
            assert port == 2525
            assert timeout > 0

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_errors: object) -> None:
            pass

        def send_message(self, message: EmailMessage) -> None:
            mail.append(message)

    monkeypatch.setattr(editor_mail.smtplib, "SMTP", LocalMailbox)

    def latest_token() -> str:
        return str(mail[-1].get_content()).split("/editor/password#", 1)[1].strip()

    settings = make_settings().model_copy(
        update={
            "database_url": SecretStr(database_url),
            "demo_mode": True,
            "admin_password_hash": SecretStr(hash_password("demo administrator")),
            "admin_logins_per_minute": 40,
            "editor_smtp_host": "mailbox.test",
            "editor_smtp_port": 2525,
            "editor_smtp_starttls": False,
            "editor_email_from": "admin@example.test",
            "editor_app_url": "https://testserver",
        }
    )
    app = create_app(settings, FakeLLM())
    with TestClient(app, base_url="https://testserver") as admin:
        email = {"email": "editor@example.test"}
        assert admin.post("/editor/accounts/invite", json=email).status_code == 403
        assert admin.post("/workspace/admin", json={"password": "demo administrator"}).is_success
        assert admin.post("/editor/accounts/invite", json=email).status_code == 202
        [account] = admin.get("/editor/accounts").json()
        assert account["status"] == "invited"
        assert mail[-1]["To"] == email["email"]

        with TestClient(app, base_url="https://testserver") as editor:
            login = {**email, "password": "first editor password"}
            unknown = {**login, "email": "unknown@example.test"}
            assert editor.post("/editor/login", json=unknown).status_code == 401
            assert editor.post("/editor/login", json=login).status_code == 401
            setup = {"token": latest_token(), "password": login["password"]}
            assert editor.post("/editor/password", json=setup).is_success
            assert editor.post("/editor/password", json=setup).status_code == 400
            response = editor.post("/editor/login", json=login)
            assert response.is_success
            assert "HttpOnly" in response.headers["set-cookie"]
            assert "Secure" in response.headers["set-cookie"]
            assert editor.get("/editor/session").json()["email"] == email["email"]
            assert editor.get("/editor/accounts").status_code == 403

            absent = editor.post("/editor/password/reset", json={"email": "other@example.test"})
            reset = editor.post("/editor/password/reset", json=email)
            assert absent.status_code == reset.status_code == 202
            assert absent.json() == reset.json()
            assert len(mail) == 2
            login["password"] = "second editor password"
            reset_body = {"token": latest_token(), "password": login["password"]}
            assert editor.post("/editor/password", json=reset_body).is_success
            assert editor.get("/editor/session").json() is None
            assert editor.post("/editor/login", json=login).is_success
            assert editor.delete("/editor/session").is_success
            assert editor.post("/editor/login", json=login).is_success
            revoked_token = editor.cookies[EDITOR_COOKIE]

            assert admin.post(f"/editor/accounts/{account['id']}/disable").is_success
            assert editor.get("/editor/session").json() is None
            assert editor.post("/editor/login", json=login).status_code == 401
            assert (
                editor.get(
                    "/editor/session", headers={"Cookie": f"{EDITOR_COOKIE}={revoked_token}"}
                ).json()
                is None
            )

            assert editor.get("/audit").status_code == 403
            response = admin.get("/audit", params={"actor": f"editor:{account['id']}"})
            assert response.is_success
            events = response.json()
            actions = [event["action"] for event in events]
            assert actions.count("editor_login_failed") == 2
            assert actions.count("password_reset_requested") == 1
            assert {
                "editor_invited",
                "editor_disabled",
                "editor_login",
                "editor_logout",
                "password_set",
            } <= set(actions)
            for event in events:
                expected_label = "Admin" if event["actor"] == "admin" else email["email"]
                assert event["actor_label"] == expected_label
            assert "unknown@example.test" not in admin.get("/audit").text
            assert "other@example.test" not in admin.get("/audit").text
            assert login["password"] not in response.text
            assert latest_token() not in response.text


async def test_editor_workspace_identity_is_durable_and_private(database_url: str) -> None:
    password = "synthetic editor password"
    settings = make_settings().model_copy(
        update={
            "database_url": SecretStr(database_url),
            "demo_mode": True,
            "admin_logins_per_minute": 30,
            "admin_password_hash": SecretStr(hash_password("test administrator")),
        }
    )
    app = create_app(settings, FakeLLM())
    one = {"email": "first@example.test", "password": password}
    two = {"email": "second@example.test", "password": password}
    with TestClient(app, base_url="https://testserver") as client:
        accounts = EditorAccounts(database_url)
        for body in (one, two):
            token = await accounts.link(body["email"], invite=True)
            assert token is not None and await accounts.set_password(token, hash_password(password))
        guest_reviews = client.get("/reviews").json()
        assert all("owner_label" not in review for review in guest_reviews)
        sample = guest_reviews[0]["id"]
        assert client.post("/editor/login", json=one).is_success
        assert client.get("/reviews").json() == []
        created = client.post("/reviews", json={"article": "Only the first editor can see this."})
        assert created.status_code == 202
        identifier = UUID(created.json()["id"])
        assert await ReviewRepository(database_url).transition(
            identifier, expected="queued", status="waiting_for_editor"
        )
        assert client.post(f"/reviews/{identifier}/decision", json={"action": "approve"}).is_success
        assert client.get(f"/reviews/{sample}").status_code == 404

        client.cookies.clear()
        assert client.post("/editor/login", json=two).is_success
        assert client.get("/reviews").json() == []
        for path in (
            f"/reviews/{identifier}",
            f"/reviews/{identifier}/assistant",
            f"/metrics/reviews?review_id={identifier}",
        ):
            assert client.get(path).status_code == 404
        assert (
            client.post(
                f"/reviews/{identifier}/decision",
                json={"action": "reject", "reason": "Test"},
            ).status_code
            == 404
        )

        client.cookies.clear()
        assert client.post("/editor/login", json=one).is_success
        [item] = client.get("/reviews").json()
        assert item["id"] == str(identifier)
        assert "owner_label" not in item
        [decision] = client.get(f"/reviews/{identifier}").json()["decisions"]
        assert decision["editor_name"] == one["email"]
        assert client.post("/workspace/admin", json={"password": "test administrator"}).is_success
        assert client.get(f"/reviews/{sample}").status_code == 200
        assert client.get("/editor/session").json() is None
        owners = {review["id"]: review["owner_label"] for review in client.get("/reviews").json()}
        assert owners[sample] == "Guest"
        assert owners[str(identifier)] == one["email"]
        first, second = client.get("/editor/accounts").json()
        assert first["email"] == one["email"]
        assert first["created_at"]
        assert first["last_sign_in"]
        assert first["last_active"] >= first["last_sign_in"]
        assert (first["reviews_submitted"], first["decisions_made"]) == (1, 1)
        assert second["email"] == two["email"]
        assert (second["reviews_submitted"], second["decisions_made"]) == (0, 0)
        assert client.post("/editor/login", json=two).is_success
        assert client.get("/metrics/summary").status_code == 403

    async with await AsyncConnection.connect(database_url) as conn:
        result = await conn.execute(
            """
            SELECT a.email FROM editor_decisions d
            JOIN editor_accounts a ON a.id = d.editor_account_id WHERE d.review_id = %s
            """,
            (identifier,),
        )
        assert await result.fetchone() == (one["email"],)
