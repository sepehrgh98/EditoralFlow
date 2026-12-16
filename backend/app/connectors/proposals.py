"""Store editor approvals separately from model-visible conversation history."""

import hashlib
import hmac
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from psycopg import AsyncConnection
from psycopg.rows import class_row
from pydantic import JsonValue, SecretStr

from app.models.connector_actions import (
    ProposalCard,
    ProposalDraft,
    ProposalStatus,
    edited_arguments,
)
from app.security.audit import AuditAction, append_event

from .tools import ConnectorTools

_DESTINATION = re.compile(r"https?://\S+|[\w.+-]+@[\w.-]+\.[a-z]{2,}", re.IGNORECASE)
_TEXT_FIELDS = frozenset({"body", "comment", "content", "description", "message", "text"})


def _may_send_text(arguments: str) -> bool:
    def contains_text(value: JsonValue) -> bool:
        if isinstance(value, dict):
            return any(
                (key.casefold() in _TEXT_FIELDS and isinstance(item, str) and bool(item.strip()))
                or contains_text(item)
                for key, item in value.items()
            )
        if isinstance(value, list):
            return any(contains_text(item) for item in value)
        return False

    return bool(_DESTINATION.search(arguments)) or contains_text(json.loads(arguments))


def _arguments_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class _Proposal:
    id: UUID
    message_id: int
    review_id: UUID
    review_version: int
    editor_id: UUID | None
    connection_id: UUID
    app: str
    tool: str
    fingerprint: str
    read_only_hint: bool
    arguments_json: str
    arguments_hash: str
    nonce: UUID
    expires_at: datetime
    status: ProposalStatus
    read_private_content: bool
    leak_warning: bool


class ProposalUnavailable(Exception):
    """No current approval matched the request."""


class ConnectorProposals:
    def __init__(self, database_url: SecretStr, key: SecretStr, tools: ConnectorTools) -> None:
        self._url = database_url
        self._key = hmac.digest(key.get_secret_value().encode(), b"connector-approval-v1", "sha256")
        self._tools = tools

    def _token(self, row: _Proposal) -> str:
        binding = json.dumps(
            [
                str(row.id),
                str(row.review_id),
                str(row.editor_id),
                row.arguments_hash,
                str(row.connection_id),
                row.tool,
                row.fingerprint,
                row.read_only_hint,
                str(row.nonce),
                row.expires_at.astimezone(UTC).isoformat(),
            ],
            separators=(",", ":"),
        )
        return hmac.new(self._key, binding.encode(), "sha256").hexdigest()

    def _card(self, row: _Proposal) -> ProposalCard:
        status = row.status
        if status == "pending" and row.expires_at <= datetime.now(UTC):
            status = "expired"
        return ProposalCard(
            id=row.id,
            app=row.app,
            tool=row.tool,
            arguments_json=row.arguments_json,
            expires_at=row.expires_at,
            status=status,
            leak_warning=row.leak_warning,
            token=self._token(row) if status == "pending" else None,
        )

    async def _audit(
        self, conn: AsyncConnection, event: AuditAction, row: _Proposal, outcome: str
    ) -> None:
        await append_event(
            conn,
            event,
            actor=f"editor:{row.editor_id}" if row.editor_id else "local",
            review_id=row.review_id,
            version=row.review_version,
            details={
                "proposal_id": str(row.id),
                "connection_id": str(row.connection_id),
                "tool": row.tool,
                "outcome": outcome,
            },
        )

    async def create(
        self,
        conn: AsyncConnection,
        message_id: int,
        review_id: UUID,
        version: int,
        draft: ProposalDraft,
    ) -> ProposalCard:
        async with conn.cursor(row_factory=class_row(_Proposal)) as cursor:
            await cursor.execute(
                """
                INSERT INTO connector_proposals (
                    id, message_id, review_version, editor_id, connection_id, app, tool,
                    fingerprint, read_only_hint, arguments_json, arguments_hash, nonce, expires_at,
                    read_private_content, leak_warning
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                          clock_timestamp() + interval '10 minutes', %s, %s)
                RETURNING *, %s::uuid AS review_id
                """,
                (
                    uuid4(),
                    message_id,
                    version,
                    draft.owner,
                    draft.connection_id,
                    draft.app,
                    draft.tool,
                    draft.fingerprint,
                    draft.read_only_hint,
                    draft.arguments_json,
                    _arguments_hash(draft.arguments_json),
                    uuid4(),
                    draft.read_private_content,
                    draft.read_private_content and _may_send_text(draft.arguments_json),
                    review_id,
                ),
            )
            row = await cursor.fetchone()
        assert row is not None
        await self._audit(conn, "connector_action_proposed", row, "pending")
        return self._card(row)

    async def history(self, owner: UUID | None, review_id: UUID) -> dict[int, list[ProposalCard]]:
        async with (
            await AsyncConnection.connect(self._url.get_secret_value(), connect_timeout=5) as conn,
            conn.cursor(row_factory=class_row(_Proposal)) as cursor,
        ):
            await cursor.execute(
                """
                SELECT p.*, m.review_id FROM connector_proposals p
                JOIN assistant_messages m ON m.id = p.message_id
                WHERE m.review_id = %s AND p.editor_id IS NOT DISTINCT FROM %s
                ORDER BY p.message_id, p.expires_at, p.id
                """,
                (review_id, owner),
            )
            result: dict[int, list[ProposalCard]] = {}
            for row in await cursor.fetchall():
                result.setdefault(row.message_id, []).append(self._card(row))
            return result

    async def _change(
        self,
        owner: UUID | None,
        review_id: UUID,
        proposal_id: UUID,
        token: str,
        *,
        status: ProposalStatus,
        replacement: str | None = None,
    ) -> _Proposal:
        async with (
            await AsyncConnection.connect(self._url.get_secret_value(), connect_timeout=5) as conn,
            conn.cursor(row_factory=class_row(_Proposal)) as cursor,
        ):
            await cursor.execute(
                """
                SELECT p.*, m.review_id FROM connector_proposals p
                JOIN assistant_messages m ON m.id = p.message_id
                WHERE p.id = %s AND m.review_id = %s AND p.editor_id IS NOT DISTINCT FROM %s
                    AND p.status = 'pending'
                FOR UPDATE OF p
                """,
                (proposal_id, review_id, owner),
            )
            row = await cursor.fetchone()
            if (
                row is None
                or not hmac.compare_digest(self._token(row), token)
                or not hmac.compare_digest(_arguments_hash(row.arguments_json), row.arguments_hash)
            ):
                raise ProposalUnavailable()
            if status == "running":
                await self._tools.admit_write(owner)
            arguments = row.arguments_json if replacement is None else replacement
            await cursor.execute(
                """
                UPDATE connector_proposals SET status = %s, nonce = %s,
                    arguments_json = %s, arguments_hash = %s, leak_warning = %s,
                    expires_at = CASE WHEN %s THEN clock_timestamp() + interval '10 minutes'
                                     ELSE expires_at END
                WHERE id = %s AND expires_at > clock_timestamp()
                RETURNING *, %s::uuid AS review_id
                """,
                (
                    status,
                    uuid4(),
                    arguments,
                    _arguments_hash(arguments),
                    row.read_private_content and _may_send_text(arguments),
                    replacement is not None,
                    row.id,
                    review_id,
                ),
            )
            updated = await cursor.fetchone()
            if updated is None:
                raise ProposalUnavailable()
            if replacement is not None:
                await self._audit(conn, "connector_action_proposed", updated, "edited")
            elif status == "running":
                await self._audit(conn, "connector_action_run", updated, "running")
            else:
                await self._audit(conn, "connector_action_result", updated, status)
            return updated

    async def edit(
        self, owner: UUID | None, review_id: UUID, proposal_id: UUID, token: str, arguments: str
    ) -> ProposalCard:
        return self._card(
            await self._change(
                owner,
                review_id,
                proposal_id,
                token,
                status="pending",
                replacement=edited_arguments(arguments),
            )
        )

    async def dismiss(
        self, owner: UUID | None, review_id: UUID, proposal_id: UUID, token: str
    ) -> ProposalCard:
        return self._card(
            await self._change(owner, review_id, proposal_id, token, status="dismissed")
        )

    async def run(
        self, owner: UUID | None, review_id: UUID, proposal_id: UUID, token: str
    ) -> ProposalCard:
        row = await self._change(owner, review_id, proposal_id, token, status="running")
        outcome: ProposalStatus = "unconfirmed"
        try:
            result = await self._tools.run_approved_write(
                owner,
                row.connection_id,
                row.tool,
                row.fingerprint,
                row.read_only_hint,
                json.loads(row.arguments_json),
            )
            if not result.isError:
                outcome = "succeeded"
        except Exception:
            # The upstream request can have taken effect before the connection failed.
            # The consumed approval is never retried and upstream details stay private.
            pass
        finally:
            updated = await self._finish(row, outcome)
        return self._card(updated)

    async def _finish(self, row: _Proposal, outcome: ProposalStatus) -> _Proposal:
        async with (
            await AsyncConnection.connect(self._url.get_secret_value(), connect_timeout=5) as conn,
            conn.cursor(row_factory=class_row(_Proposal)) as cursor,
        ):
            await cursor.execute(
                """
                UPDATE connector_proposals SET status = %s WHERE id = %s AND status = 'running'
                RETURNING *, %s::uuid AS review_id
                """,
                (outcome, row.id, row.review_id),
            )
            updated = await cursor.fetchone()
            if updated is None:
                raise ProposalUnavailable()
            await self._audit(conn, "connector_action_result", updated, outcome)
            return updated
