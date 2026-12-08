from email.message import EmailMessage
from typing import Self

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.api.editor_accounts import EDITOR_COOKIE
from app.main import create_app
from app.security.workspaces import hash_password
from app.services import editor_mail
from tests.fakes import FakeLLM
from tests.test_api import make_settings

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
