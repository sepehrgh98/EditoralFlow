"""Postgres storage for what each editor did with findings, and the habits learned from it."""

from typing import Any, Literal, LiteralString
from uuid import UUID

from psycopg import AsyncConnection

from app.memory.findings import ReviewFinding
from app.memory.learn import Habit, HabitKey, Signal, SignalAction, evaluate_habit, habit_key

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
    """Append a signal unless it repeats the finding's current state, then relearn its habit."""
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
    key = habit_key(finding)
    if key is not None:
        await _relearn(conn, editor, key)


async def _relearn(conn: AsyncConnection[Any], editor: UUID | None, key: HabitKey) -> None:
    """Apply the learning rules to every signal for this habit, including the one just added."""
    # Signals from two reviews at once must each see the other, whichever commits last.
    await conn.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"editor-memory:{editor}",)
    )
    cursor = await conn.execute(
        """
        SELECT action, created_at, review_id, version, finding_ref, quote, clock_timestamp()
        FROM editor_signals
        WHERE editor_account_id IS NOT DISTINCT FROM %s
            AND section = %s AND category = %s AND place = %s
        ORDER BY created_at, id
        """,
        (editor, key.section, key.category, key.place),
    )
    rows = await cursor.fetchall()
    habit = evaluate_habit(key, [Signal(key, *row[:6]) for row in rows], rows[-1][6])
    values = (habit.dismissed, habit.total, habit.reviews, habit.active, habit.fades_at)
    owner = (editor, key.section, key.category, key.place)
    # A habit keeps its start date until it switches off or fades.
    updated = await conn.execute(
        """
        UPDATE editor_preferences SET dismissed = %s, total = %s, reviews = %s,
            turned_on_at = CASE WHEN %s AND NOT (active AND fades_at > clock_timestamp())
                THEN clock_timestamp() ELSE turned_on_at END,
            active = %s, fades_at = %s
        WHERE editor_account_id IS NOT DISTINCT FROM %s
            AND section = %s AND category = %s AND place = %s
        """,
        (*values[:3], habit.active, *values[3:], *owner),
    )
    if updated.rowcount == 0 and habit.active:
        await conn.execute(
            """
            INSERT INTO editor_preferences
                (dismissed, total, reviews, active, fades_at,
                 editor_account_id, section, category, place)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (*values, *owner),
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

    async def habits(self, editor: UUID | None) -> list[Habit]:
        """The editor's active habits, oldest first. Faded ones are left out."""
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            cursor = await conn.execute(
                """
                SELECT section, category, place, dismissed, total, reviews, active, fades_at
                FROM editor_preferences
                WHERE editor_account_id IS NOT DISTINCT FROM %s
                    AND active AND fades_at > clock_timestamp()
                ORDER BY turned_on_at, id
                """,
                (editor,),
            )
            return [Habit(HabitKey(*row[:3]), *row[3:]) for row in await cursor.fetchall()]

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
