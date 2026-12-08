"""Editor-scoped connector storage. Only encrypted token bytes reach Postgres."""

from base64 import b64decode
from dataclasses import dataclass
from datetime import datetime
from os import urandom
from uuid import UUID, uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from mcp.shared.auth import OAuthToken
from psycopg import AsyncConnection
from psycopg.rows import class_row
from pydantic import SecretStr

from .client import validate_http_endpoint

_NONCE_BYTES = 12


@dataclass(frozen=True)
class Connection:
    id: UUID
    endpoint: str
    created_at: datetime


class TokenCipher:
    def __init__(self, encoded_key: SecretStr) -> None:
        try:
            key = b64decode(encoded_key.get_secret_value(), altchars=b"-_", validate=True)
        except ValueError:
            raise ValueError("CONNECTOR_TOKEN_KEY must be a base64-encoded 32-byte key.") from None
        if len(key) != 32:
            raise ValueError("CONNECTOR_TOKEN_KEY must be a base64-encoded 32-byte key.")
        self._cipher = AESGCM(key)

    @staticmethod
    def _context(editor_id: UUID | None, connection_id: UUID) -> bytes:
        owner = b"local" if editor_id is None else editor_id.bytes
        return b"connector-token-v1:" + connection_id.bytes + owner

    def seal(self, tokens: OAuthToken, *, editor_id: UUID | None, connection_id: UUID) -> bytes:
        nonce = urandom(_NONCE_BYTES)
        encrypted = self._cipher.encrypt(
            nonce, tokens.model_dump_json().encode(), self._context(editor_id, connection_id)
        )
        return nonce + encrypted

    def open(self, encrypted: bytes, *, editor_id: UUID | None, connection_id: UUID) -> OAuthToken:
        try:
            plaintext = self._cipher.decrypt(
                encrypted[:_NONCE_BYTES],
                encrypted[_NONCE_BYTES:],
                self._context(editor_id, connection_id),
            )
            return OAuthToken.model_validate_json(plaintext)
        except (InvalidTag, ValueError):
            raise ValueError("Connector credentials could not be decrypted.") from None


class ConnectorStore:
    """Use the verified editor ID, or None for the single trusted local user."""

    def __init__(self, database_url: SecretStr, key: SecretStr) -> None:
        self._database_url = database_url
        self._tokens = TokenCipher(key)

    async def create(self, editor_id: UUID | None, endpoint: str) -> Connection:
        validate_http_endpoint(endpoint)
        connection_id = uuid4()
        async with (
            await AsyncConnection.connect(
                self._database_url.get_secret_value(), connect_timeout=5
            ) as conn,
            conn.cursor(row_factory=class_row(Connection)) as cursor,
        ):
            await cursor.execute(
                """
                INSERT INTO connector_connections (id, editor_id, endpoint)
                VALUES (%s, %s, %s)
                RETURNING id, endpoint, created_at
                """,
                (connection_id, editor_id, endpoint),
            )
            result = await cursor.fetchone()
        assert result is not None
        return result

    async def list(self, editor_id: UUID | None) -> list[Connection]:
        async with (
            await AsyncConnection.connect(
                self._database_url.get_secret_value(), connect_timeout=5
            ) as conn,
            conn.cursor(row_factory=class_row(Connection)) as cursor,
        ):
            await cursor.execute(
                """
                SELECT id, endpoint, created_at FROM connector_connections
                WHERE editor_id IS NOT DISTINCT FROM %s ORDER BY created_at, id
                """,
                (editor_id,),
            )
            return await cursor.fetchall()

    async def save_tokens(
        self, editor_id: UUID | None, connection_id: UUID, tokens: OAuthToken
    ) -> bool:
        encrypted = self._tokens.seal(tokens, editor_id=editor_id, connection_id=connection_id)
        async with await AsyncConnection.connect(
            self._database_url.get_secret_value(), connect_timeout=5
        ) as conn:
            cursor = await conn.execute(
                """
                UPDATE connector_connections SET encrypted_tokens = %s
                WHERE id = %s AND editor_id IS NOT DISTINCT FROM %s
                """,
                (encrypted, connection_id, editor_id),
            )
            return cursor.rowcount == 1

    async def load_tokens(self, editor_id: UUID | None, connection_id: UUID) -> OAuthToken | None:
        async with await AsyncConnection.connect(
            self._database_url.get_secret_value(), connect_timeout=5
        ) as conn:
            cursor = await conn.execute(
                """
                SELECT encrypted_tokens FROM connector_connections
                WHERE id = %s AND editor_id IS NOT DISTINCT FROM %s
                """,
                (connection_id, editor_id),
            )
            row = await cursor.fetchone()
        if row is None or row[0] is None:
            return None
        return self._tokens.open(row[0], editor_id=editor_id, connection_id=connection_id)
