"""Demo sessions, prepared reviews and expiry in Postgres."""

from secrets import token_urlsafe
from uuid import UUID, uuid4

from langchain_core.runnables import RunnableConfig
from psycopg import AsyncConnection

from app.models.review import AgentResult, EditorialReviewResponse, Issue
from app.security.audit import append_event
from app.security.workspaces import hash_token
from app.workflows.review_graph import ReviewGraph

SAMPLES = (
    ("The findings was surprising.", "The findings were surprising."),
    ("The researchers has published the report.", "The researchers have published the report."),
)
ADMIN_TTL_SECONDS = 8 * 3600


class WorkspaceRepository:
    def __init__(self, database_url: str, ttl_days: int) -> None:
        self._url = database_url
        self.ttl_seconds = ttl_days * 86400

    async def active_workspace(self, token: str | None) -> UUID | None:
        if not token:
            return None
        async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
            cursor = await conn.execute(
                "SELECT id FROM workspaces WHERE token_hash = %s AND expires_at > now()",
                (hash_token(token),),
            )
            row = await cursor.fetchone()
        return row[0] if row else None

    async def create(self, graph: ReviewGraph) -> tuple[UUID, str]:
        workspace = uuid4()
        token = token_urlsafe(32)
        async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
            await conn.execute(
                """
                INSERT INTO workspaces (id, token_hash, expires_at)
                VALUES (%s, %s, now() + make_interval(secs => %s))
                """,
                (workspace, hash_token(token), self.ttl_seconds),
            )
            for article, correction in SAMPLES:
                review_id = uuid4()
                result = EditorialReviewResponse(
                    grammar_result=AgentResult(
                        score=90,
                        summary="One agreement issue.",
                        issues=[
                            Issue(
                                type="grammar",
                                text=article,
                                issue="Check subject and verb agreement.",
                                suggestion=correction,
                            )
                        ],
                    ),
                    style_result=AgentResult(score=100, summary="No style issues.", issues=[]),
                    summary="Review the highlighted grammar correction.",
                )
                config: RunnableConfig = {"configurable": {"thread_id": str(review_id)}}
                await graph.aupdate_state(
                    config,
                    {
                        "article": article,
                        "original_draft": article,
                        "review_version": 1,
                        "response": result,
                    },
                    as_node="merge_results",
                )
                await graph.ainvoke(None, config, durability="sync")
                await conn.execute(
                    """
                    INSERT INTO reviews (id, workspace_id, status, current_version, is_sample)
                    VALUES (%s, %s, 'waiting_for_editor', 1, true)
                    """,
                    (review_id, workspace),
                )
                await conn.execute(
                    """
                    INSERT INTO review_versions (review_id, version, text, created_by)
                    VALUES (%s, 1, %s, 'writer')
                    """,
                    (review_id, article),
                )
        return workspace, token

    async def editor_workspace(self, account: UUID) -> UUID:
        async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
            await conn.execute(
                """
                INSERT INTO workspaces (id, token_hash, expires_at, editor_account_id)
                VALUES (%s, %s, 'infinity', %s)
                ON CONFLICT (editor_account_id) DO NOTHING
                """,
                (uuid4(), hash_token(token_urlsafe(32)), account),
            )
            cursor = await conn.execute(
                "SELECT id FROM workspaces WHERE editor_account_id = %s", (account,)
            )
            row = await cursor.fetchone()
            assert row is not None
            return row[0]

    async def mcp_workspace(self, token: str) -> UUID:
        """A bearer credential has its own scope and cannot see browser workspaces."""
        async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
            cursor = await conn.execute(
                """
                INSERT INTO workspaces (id, token_hash, expires_at)
                VALUES (%s, %s, now() + make_interval(secs => %s))
                ON CONFLICT (token_hash) DO UPDATE SET
                    expires_at = GREATEST(workspaces.expires_at, EXCLUDED.expires_at)
                RETURNING id
                """,
                (uuid4(), hash_token("mcp:" + token), self.ttl_seconds),
            )
            row = await cursor.fetchone()
            assert row is not None
            return row[0]

    async def is_admin(self, token: str | None) -> bool:
        if not token:
            return False
        async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
            cursor = await conn.execute(
                "SELECT 1 FROM admin_sessions WHERE token_hash = %s AND expires_at > now()",
                (hash_token(token),),
            )
            return await cursor.fetchone() is not None

    async def admin_login(self) -> str:
        token = token_urlsafe(32)
        async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
            await conn.execute(
                """
                INSERT INTO admin_sessions (token_hash, expires_at)
                VALUES (%s, now() + make_interval(secs => %s))
                """,
                (hash_token(token), ADMIN_TTL_SECONDS),
            )
            await append_event(conn, "admin_login", actor="admin")
        return token

    async def admin_logout(self, token: str | None) -> None:
        if token:
            async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
                await conn.execute(
                    "DELETE FROM admin_sessions WHERE token_hash = %s", (hash_token(token),)
                )

    async def expire(self) -> None:
        """Remove one batch of expired workspaces. Skip reviews active in a worker."""
        async with await AsyncConnection.connect(self._url, connect_timeout=5) as conn:
            await conn.execute("DELETE FROM admin_sessions WHERE expires_at <= now()")
            await conn.execute("DELETE FROM editor_sessions WHERE expires_at <= now()")
            await conn.execute("DELETE FROM editor_password_links WHERE expires_at <= now()")
            await conn.execute(
                """
                DELETE FROM demo_requests
                WHERE at <= now() - make_interval(secs => %s)
                """,
                (self.ttl_seconds,),
            )
            cursor = await conn.execute(
                """
                SELECT id FROM workspaces WHERE expires_at <= now()
                ORDER BY expires_at LIMIT 50 FOR UPDATE SKIP LOCKED
                """
            )
            for (workspace,) in await cursor.fetchall():
                reviews = await conn.execute(
                    "SELECT id FROM reviews WHERE workspace_id = %s ORDER BY id",
                    (workspace,),
                )
                review_ids = [row[0] for row in await reviews.fetchall()]
                if review_ids:
                    locks = await conn.execute(
                        """
                        SELECT pg_try_advisory_xact_lock(hashtextextended(id::text, 0))
                        FROM unnest(%s::uuid[]) AS id
                        """,
                        (review_ids,),
                    )
                    if not all(row[0] for row in await locks.fetchall()):
                        continue
                    threads = [str(review_id) for review_id in review_ids]
                    await conn.execute(
                        "DELETE FROM checkpoint_writes WHERE thread_id = ANY(%s)", (threads,)
                    )
                    await conn.execute(
                        "DELETE FROM checkpoints WHERE thread_id = ANY(%s)", (threads,)
                    )
                    await conn.execute(
                        "DELETE FROM checkpoint_blobs WHERE thread_id = ANY(%s)", (threads,)
                    )
                    await conn.execute(
                        "DELETE FROM assistant_messages WHERE review_id = ANY(%s)", (review_ids,)
                    )
                    await conn.execute(
                        "DELETE FROM editor_decisions WHERE review_id = ANY(%s)", (review_ids,)
                    )
                    await conn.execute(
                        "DELETE FROM review_versions WHERE review_id = ANY(%s)", (review_ids,)
                    )
                    await conn.execute("DELETE FROM reviews WHERE workspace_id = %s", (workspace,))
                await conn.execute("DELETE FROM workspaces WHERE id = %s", (workspace,))
