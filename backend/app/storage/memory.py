"""Postgres storage for what each editor did with style and grammar findings."""

from typing import Any, Literal, LiteralString
from uuid import UUID

from psycopg import AsyncConnection

from app.memory.findings import ReviewFinding

type SignalAction = Literal["dismissed", "undone", "kept"]
type DismissReason = Literal["not_an_error", "house_exception", "dont_care"]

# The newest signal for a finding is its current state.
_LATEST = """
    SELECT DISTINCT ON (finding_ref) finding_ref, action FROM editor_signals
    WHERE review_id = %s AND version = %s
"""


async def append_signal(
    conn: AsyncConnection[Any],
    action: SignalAction,
    finding: ReviewFinding,
    *,
    review_id: UUID,
    version: int,
    editor: UUID | None,
    reason: DismissReason | None = None,
) -> None:
    """Append a signal unless it repeats the finding's current state."""
    cursor = await conn.execute(
        f"{_LATEST} AND editor_account_id IS NOT DISTINCT FROM %s AND finding_ref = %s"
        " ORDER BY finding_ref, id DESC",
        (review_id, version, editor, finding.ref),
    )
    latest = await cursor.fetchone()
    current = latest[1] if latest else None
    # Undo only means something for a dismissed finding.
    if current == action or (action == "undone" and current != "dismissed"):
        return
    await conn.execute(
        """
        INSERT INTO editor_signals
            (editor_account_id, review_id, version, finding_ref, action, section, category,
             place, quote, reason)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            editor,
            review_id,
            version,
            finding.ref,
            action,
            finding.section,
            finding.category,
            finding.place,
            finding.quote,
            reason,
        ),
    )


class MemoryStore:
    """Signals belong to one editor account, or to the local user when `editor` is None."""

    def __init__(self, database_url: str) -> None:
        self._database_url = database_url

    async def record(
        self,
        action: SignalAction,
        finding: ReviewFinding,
        *,
        review_id: UUID,
        version: int,
        editor: UUID | None,
        reason: DismissReason | None = None,
    ) -> bool:
        """Save a signal. False if the review stopped waiting for a decision on this version."""
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            # The lock orders this against a decision saved at the same moment.
            cursor = await conn.execute(
                """
                SELECT 1 FROM reviews WHERE id = %s AND current_version = %s
                    AND status = 'waiting_for_editor' FOR UPDATE
                """,
                (review_id, version),
            )
            if await cursor.fetchone() is None:
                return False
            await append_signal(
                conn,
                action,
                finding,
                review_id=review_id,
                version=version,
                editor=editor,
                reason=reason,
            )
            return True

    async def dismissed_by(
        self, review_id: UUID, version: int, editor: UUID | None
    ) -> frozenset[str]:
        return await self._dismissed(
            f"{_LATEST} AND editor_account_id IS NOT DISTINCT FROM %s"
            " ORDER BY finding_ref, id DESC",
            (review_id, version, editor),
        )

    async def dismissed(self, review_id: UUID, version: int) -> frozenset[str]:
        """Dismissals by whoever owns the review, so a revision leaves those words alone."""
        return await self._dismissed(
            f"{_LATEST} ORDER BY finding_ref, id DESC", (review_id, version)
        )

    async def _dismissed(self, query: LiteralString, values: tuple[object, ...]) -> frozenset[str]:
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            cursor = await conn.execute(query, values)
            return frozenset(
                ref for ref, action in await cursor.fetchall() if action == "dismissed"
            )
