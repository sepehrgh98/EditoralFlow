"""Editor credentials and one-time links in Postgres."""

from secrets import token_urlsafe
from uuid import UUID, uuid4

from psycopg import AsyncConnection

from app.security.audit import append_event
from app.security.workspaces import hash_token

SESSION_SECONDS = 8 * 3600


class EditorAccounts:
    def __init__(self, database_url: str) -> None:
        self._url = database_url

    async def link(self, email: str, *, invite: bool) -> str | None:
        token = token_urlsafe(32)
        async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
            if invite:
                await conn.execute(
                    "INSERT INTO editor_accounts (id, email) VALUES (%s, %s) "
                    "ON CONFLICT DO NOTHING",
                    (uuid4(), email),
                )
            cursor = await conn.execute(
                """
                SELECT id FROM editor_accounts WHERE email = %s AND NOT disabled
                    AND (password_hash IS NULL) = %s FOR UPDATE
                """,
                (email, invite),
            )
            row = await cursor.fetchone()
            if row is None:
                return None
            await conn.execute(
                """
                INSERT INTO editor_password_links (account_id, token_hash, purpose, expires_at)
                VALUES (%s, %s, %s, now() + make_interval(secs => %s))
                ON CONFLICT (account_id) DO UPDATE SET token_hash = EXCLUDED.token_hash,
                    purpose = EXCLUDED.purpose, expires_at = EXCLUDED.expires_at
                """,
                (
                    row[0],
                    hash_token(token),
                    "invite" if invite else "reset",
                    86400 if invite else 1800,
                ),
            )
            if invite:
                await append_event(
                    conn, "editor_invited", actor="admin", details={"editor_id": str(row[0])}
                )
            else:
                await append_event(conn, "password_reset_requested", actor=f"editor:{row[0]}")
        return token

    async def set_password(self, token: str, password_hash: str) -> bool:
        token_hash = hash_token(token)
        async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
            cursor = await conn.execute(
                """
                SELECT id FROM editor_accounts WHERE NOT disabled AND id = (
                    SELECT account_id FROM editor_password_links WHERE token_hash = %s
                ) FOR UPDATE
                """,
                (token_hash,),
            )
            row = await cursor.fetchone()
            if row is None:
                return False
            account = row[0]
            consumed = await conn.execute(
                """
                DELETE FROM editor_password_links WHERE account_id = %s AND token_hash = %s
                    AND expires_at > now()
                """,
                (account, token_hash),
            )
            if consumed.rowcount != 1:
                return False
            await conn.execute(
                "UPDATE editor_accounts SET password_hash = %s WHERE id = %s",
                (password_hash, account),
            )
            await conn.execute("DELETE FROM editor_sessions WHERE account_id = %s", (account,))
            await append_event(conn, "password_set", actor=f"editor:{account}")
        return True

    async def credentials(self, email: str) -> tuple[UUID, str] | None:
        async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
            cursor = await conn.execute(
                """
                SELECT id, password_hash FROM editor_accounts WHERE email = %s
                    AND NOT disabled AND password_hash IS NOT NULL
                """,
                (email,),
            )
            row = await cursor.fetchone()
        return (row[0], row[1]) if row else None

    async def login(self, account: UUID, verified_hash: str) -> str | None:
        token = token_urlsafe(32)
        async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
            cursor = await conn.execute(
                """
                INSERT INTO editor_sessions (token_hash, account_id, expires_at)
                SELECT %s, id, now() + make_interval(secs => %s) FROM editor_accounts
                WHERE id = %s AND NOT disabled AND password_hash = %s FOR UPDATE
                """,
                (hash_token(token), SESSION_SECONDS, account, verified_hash),
            )
            if cursor.rowcount != 1:
                return None
            await append_event(conn, "editor_login", actor=f"editor:{account}")
        return token

    async def session(self, token: str | None) -> tuple[UUID, str] | None:
        if not token:
            return None
        async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
            cursor = await conn.execute(
                """
                SELECT a.id, a.email FROM editor_sessions s JOIN editor_accounts a
                    ON a.id = s.account_id
                WHERE s.token_hash = %s AND s.expires_at > now() AND NOT a.disabled
                """,
                (hash_token(token),),
            )
            row = await cursor.fetchone()
        return (row[0], row[1]) if row else None

    async def failed_login(self, email: str) -> None:
        async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
            cursor = await conn.execute("SELECT id FROM editor_accounts WHERE email = %s", (email,))
            row = await cursor.fetchone()
            if row is not None:
                await append_event(conn, "editor_login_failed", actor=f"editor:{row[0]}")

    async def logout(self, token: str | None) -> None:
        if token:
            async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
                cursor = await conn.execute(
                    "DELETE FROM editor_sessions WHERE token_hash = %s AND expires_at > now() "
                    "RETURNING account_id",
                    (hash_token(token),),
                )
                row = await cursor.fetchone()
                if row is not None:
                    await append_event(conn, "editor_logout", actor=f"editor:{row[0]}")

    async def list(self) -> list[tuple[UUID, str, str]]:
        async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
            cursor = await conn.execute(
                """
                SELECT id, email, CASE WHEN disabled THEN 'disabled'
                    WHEN password_hash IS NULL THEN 'invited' ELSE 'active' END
                FROM editor_accounts ORDER BY email
                """
            )
            return [(row[0], row[1], row[2]) for row in await cursor.fetchall()]

    async def disable(self, account: UUID) -> bool:
        async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
            updated = await conn.execute(
                "UPDATE editor_accounts SET disabled = true WHERE id = %s AND NOT disabled",
                (account,),
            )
            await conn.execute("DELETE FROM editor_sessions WHERE account_id = %s", (account,))
            await conn.execute(
                "DELETE FROM editor_password_links WHERE account_id = %s", (account,)
            )
            if updated.rowcount == 1:
                await append_event(
                    conn, "editor_disabled", actor="admin", details={"editor_id": str(account)}
                )
                return True
            cursor = await conn.execute("SELECT 1 FROM editor_accounts WHERE id = %s", (account,))
            return await cursor.fetchone() is not None
