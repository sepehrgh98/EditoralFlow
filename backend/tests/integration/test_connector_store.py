from base64 import urlsafe_b64encode
from os import urandom
from uuid import uuid4

import pytest
from mcp.shared.auth import OAuthToken
from psycopg import AsyncConnection
from pydantic import SecretStr

from app.connectors.store import ConnectorStore
from app.storage.reviews import ReviewRepository

pytestmark = pytest.mark.integration


async def test_connector_store_scopes_records_and_persists_only_encrypted_tokens(database_url: str):
    reviews = ReviewRepository(database_url)
    await reviews.initialize()
    await reviews.initialize()
    owner, other = uuid4(), uuid4()
    async with await AsyncConnection.connect(database_url) as conn:
        await conn.execute(
            "INSERT INTO editor_accounts (id, email) VALUES (%s, %s), (%s, %s)",
            (owner, "owner@example.invalid", other, "other@example.invalid"),
        )
    key = SecretStr(urlsafe_b64encode(urandom(32)).decode())
    store = ConnectorStore(SecretStr(database_url), key)
    connection = await store.create(owner, "https://mailbox.example.invalid/mcp")
    local = await store.create(None, "http://127.0.0.1:8765/mcp")
    tokens = OAuthToken(access_token="fixture-access", refresh_token="fixture-refresh")

    assert await store.list(owner) == [connection]
    assert await store.list(other) == []
    assert await store.list(None) == [local]
    assert await store.load_tokens(owner, connection.id) is None
    assert await store.save_tokens(owner, connection.id, tokens)
    assert not await store.save_tokens(other, connection.id, tokens)
    assert await store.load_tokens(other, connection.id) is None
    assert await store.load_tokens(None, connection.id) is None
    assert (
        await ConnectorStore(SecretStr(database_url), key).load_tokens(owner, connection.id)
        == tokens
    )
    async with await AsyncConnection.connect(database_url) as conn:
        cursor = await conn.execute(
            "SELECT encrypted_tokens FROM connector_connections WHERE id = %s", (connection.id,)
        )
        row = await cursor.fetchone()
        assert row is not None and isinstance(row[0], bytes)
        assert b"fixture-access" not in row[0] and b"fixture-refresh" not in row[0]
        await conn.execute("DELETE FROM editor_accounts WHERE id = %s", (owner,))
    assert await store.list(owner) == []
