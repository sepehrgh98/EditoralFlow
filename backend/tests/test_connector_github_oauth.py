import json
from contextlib import asynccontextmanager, nullcontext
from datetime import UTC, datetime
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from mcp.shared.auth import OAuthClientInformationFull, OAuthMetadata, OAuthToken
from pydantic import SecretStr

from app.connectors import client, oauth
from app.connectors.client import ConnectorPermissionError
from app.connectors.store import Connection, ConnectorStore, OAuthRegistration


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


CALLBACK = "http://127.0.0.1:8000/connectors/oauth/callback"


def saved_github_service(monkeypatch, respond, *, expires_at=None):
    """A saved GitHub App sign-in whose requests go to a scripted server."""
    connection = Connection(
        id=uuid4(), endpoint=str(oauth.GITHUB_MCP_URL), created_at=datetime.now(UTC), connected=True
    )
    registration = OAuthRegistration(
        client=OAuthClientInformationFull.model_validate(
            {
                "client_id": "fixture-client",
                "client_secret": "fixture-secret",
                "redirect_uris": [CALLBACK],
                "token_endpoint_auth_method": "client_secret_post",
                "issuer": oauth.GITHUB_ISSUER,
            }
        ),
        metadata=OAuthMetadata.model_validate(
            {
                "issuer": oauth.GITHUB_ISSUER,
                "authorization_endpoint": str(oauth.GITHUB_AUTHORIZE_URL),
                "token_endpoint": str(oauth.GITHUB_TOKEN_URL),
                "response_types_supported": ["code"],
            }
        ),
        expires_at=expires_at,
    )
    tokens = OAuthToken(access_token="ghu_old", refresh_token="ghr_old")
    store = Mock(spec=ConnectorStore)
    store.oauth_lock = Mock(side_effect=lambda _: nullcontext())
    store.load_oauth = AsyncMock(return_value=(connection, tokens, registration))
    store.save_tokens = AsyncMock(return_value=True)
    monkeypatch.setattr(client, "DemoConnectorTransport", lambda _: httpx.MockTransport(respond))
    service = oauth.ConnectorOAuth(store, CALLBACK)
    service.destinations = Mock()
    return service, store, connection


def mcp_response(request, call_response):
    if request.method != "POST":
        return httpx.Response(405)
    message = json.loads(request.content)
    if message["method"] == "initialize":
        result = {
            "protocolVersion": message["params"]["protocolVersion"],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "fixture", "version": "1"},
        }
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "result": result})
    if message["method"] == "tools/call":
        return call_response
    return httpx.Response(202)


async def test_scope_challenge_is_reported_without_a_new_sign_in(monkeypatch):
    urls = []

    def respond(request):
        urls.append(request.url)
        return mcp_response(
            request,
            httpx.Response(
                403,
                headers={"WWW-Authenticate": 'Bearer error="insufficient_scope", scope="repo"'},
                text="private upstream detail",
            ),
        )

    service, _, connection = saved_github_service(monkeypatch, respond)
    with pytest.raises(ConnectorPermissionError) as error:
        async with service.session(None, connection.id) as session:
            await session.call_tool("get_latest_release", {"owner": "cli", "repo": "cli"})
    assert "lacks a required permission" in str(error.value)
    assert "upstream detail" not in str(error.value)
    assert set(urls) == {oauth.GITHUB_MCP_URL}


async def test_expired_github_app_token_is_renewed(monkeypatch):
    def respond(request):
        if request.url == oauth.GITHUB_TOKEN_URL:
            form = parse_qs(request.content.decode())
            assert form["grant_type"] == ["refresh_token"]
            assert form["refresh_token"] == ["ghr_old"]
            assert form["client_secret"] == ["fixture-secret"]
            return httpx.Response(
                200,
                json={
                    "access_token": "ghu_new",
                    "refresh_token": "ghr_new",
                    "token_type": "bearer",
                    "expires_in": 28800,
                },
            )
        assert request.headers["authorization"] == "Bearer ghu_new"
        return mcp_response(request, httpx.Response(500))

    service, store, connection = saved_github_service(monkeypatch, respond, expires_at=1.0)
    async with service.session(None, connection.id):
        pass
    saved = store.save_tokens.await_args.args[2]
    assert (saved.access_token, saved.refresh_token) == ("ghu_new", "ghr_new")
