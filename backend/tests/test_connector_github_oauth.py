from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from app.connectors import oauth
from app.connectors.store import Connection, ConnectorStore


async def test_github_oauth_uses_pre_registered_client(monkeypatch):
    calls = []
    connection = Connection(
        id=uuid4(), endpoint=str(oauth.GITHUB_MCP_URL), created_at=datetime.now(UTC)
    )

    async def save_tokens(owner, connection_id, tokens, registration):
        assert connection_id == connection.id
        assert tokens.access_token == "fixture-token"
        assert registration.client.issuer == oauth.GITHUB_ISSUER
        return True

    store = Mock(spec=ConnectorStore)
    store.create = AsyncMock(return_value=connection)
    store.save_tokens = AsyncMock(side_effect=save_tokens)

    resource_metadata = (
        "https://api.githubcopilot.com/.well-known/oauth-protected-resource/mcp/readonly"
    )
    issuer_metadata = "https://github.com/.well-known/oauth-authorization-server/login/oauth"

    def respond(request):
        url = str(request.url)
        calls.append(url)
        if url == resource_metadata:
            return httpx.Response(
                200,
                json={
                    "resource": str(oauth.GITHUB_MCP_URL),
                    "authorization_servers": [oauth.GITHUB_ISSUER],
                    "scopes_supported": ["repo", "write:packages"],
                },
            )
        if url == issuer_metadata:
            return httpx.Response(
                200,
                json={
                    "issuer": oauth.GITHUB_ISSUER,
                    "authorization_endpoint": str(oauth.GITHUB_AUTHORIZE_URL),
                    "token_endpoint": str(oauth.GITHUB_TOKEN_URL),
                    "code_challenge_methods_supported": ["S256"],
                },
            )
        if request.url == oauth.GITHUB_TOKEN_URL:
            assert request.headers["accept"] == "application/json"
            form = parse_qs(request.content.decode())
            assert form["client_secret"] == ["fixture-secret"]
            assert form["client_id"] == ["fixture-client"]
            assert form["code"] == ["fixture-code"]
            assert form["code_verifier"]
            return httpx.Response(
                200, json={"access_token": "fixture-token", "token_type": "bearer"}
            )
        assert request.url == oauth.GITHUB_MCP_URL
        if request.headers.get("authorization") == "Bearer fixture-token":
            return httpx.Response(200)
        return httpx.Response(
            401, headers={"WWW-Authenticate": f'Bearer resource_metadata="{resource_metadata}"'}
        )

    @asynccontextmanager
    async def session(url, *, auth, oauth_request_hook, **kwargs):
        async with httpx.AsyncClient(
            auth=auth,
            transport=httpx.MockTransport(respond),
            event_hooks={"request": [oauth_request_hook]},
        ) as client:
            assert (await client.post(url)).status_code == 200
            yield

    monkeypatch.setattr(oauth, "open_http_session", session)
    service = oauth.ConnectorOAuth(
        store,
        "http://127.0.0.1:8000/connectors/oauth/callback",
        github_client_id="fixture-client",
        github_client_secret=SecretStr("fixture-secret"),
    )
    try:
        connection_id, browser_url = await service.start(None, str(oauth.GITHUB_MCP_URL))
        assert connection_id == connection.id
        params = parse_qs(urlsplit(browser_url).query)
        assert params["client_id"] == ["fixture-client"]
        assert params["code_challenge_method"] == ["S256"]
        assert "scope" not in params
        assert await service.callback(None, params["state"][0], "fixture-code")
    finally:
        await service.close()
    assert calls == [
        str(oauth.GITHUB_MCP_URL),
        resource_metadata,
        issuer_metadata,
        str(oauth.GITHUB_TOKEN_URL),
        str(oauth.GITHUB_MCP_URL),
    ]


@pytest.mark.parametrize("url", ["https://example.org/token", str(oauth.GITHUB_MCP_URL)])
async def test_github_oauth_blocks_unexpected_token_destination(url):
    request = httpx.Request("POST", url, data={"grant_type": "authorization_code"})
    with pytest.raises(oauth.ConnectorOAuthError, match="unexpected token destination"):
        await oauth._github_oauth_request(request)
