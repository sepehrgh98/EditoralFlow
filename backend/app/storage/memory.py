"""Postgres storage for what each editor did with findings, and the habits learned from it."""

from collections.abc import Collection
from dataclasses import dataclass
from typing import Any, Literal, LiteralString
from uuid import UUID

from psycopg import AsyncConnection, sql
from psycopg.rows import dict_row

from app.memory.apply import match_habits
from app.memory.findings import ReviewFinding
from app.memory.learn import Habit, HabitKey, Signal, SignalAction, evaluate_habit, habit_key
from app.memory.precedents import Precedent
from app.models.editor_decision import ClaimOverride
from app.models.fact_check import ClaimResult
from app.security.audit import append_event

type DismissReason = Literal["not_an_error", "house_exception", "dont_care"]

# Any signal on a finding is the editor's own choice, so it is no longer grouped.
_GROUPED = """
    FROM grouped_findings g
    JOIN editor_preferences p ON p.id = g.preference_id
    WHERE NOT EXISTS (
        SELECT 1 FROM memory_settings m WHERE m.paused
        AND m.editor_account_id IS NOT DISTINCT FROM p.editor_account_id
    ) AND NOT EXISTS (
        SELECT 1 FROM review_finding_choices s
        WHERE s.review_id = g.review_id AND s.version = g.version
            AND s.finding_ref = g.finding_ref
            AND s.editor_account_id IS NOT DISTINCT FROM p.editor_account_id
    )
"""


@dataclass(frozen=True)
class GroupedFinding:
    ref: str
    preference_id: int
    category: str
    place: str
    dismissed: int
    total: int
    new: bool  # The habit took effect for the first time in this draft version


# Current choices are independent of the learning history.
_CHOICES = """
    SELECT finding_ref, action FROM review_finding_choices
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
    await lock_memory(conn, editor)
    cursor = await conn.execute(
        f"{_CHOICES} AND editor_account_id IS NOT DISTINCT FROM %s AND finding_ref = %s"
        " ORDER BY finding_ref",
        (review_id, version, editor, finding.ref),
    )
    latest = await cursor.fetchone()
    current = latest[1] if latest else None
    # Undo only means something for a dismissed finding.
    if current == action or (action == "undone" and current != "dismissed"):
        return
    paused = await is_paused(conn, editor)
    await conn.execute(
        """
        INSERT INTO review_finding_choices (editor_account_id,review_id,version,finding_ref,action)
        VALUES (%s,%s,%s,%s,%s)
        ON CONFLICT (editor_account_id,review_id,version,finding_ref)
        DO UPDATE SET action=excluded.action
    """,
        (editor, review_id, version, finding.ref, action),
    )
    if paused:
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


async def append_precedents(
    conn: AsyncConnection[Any],
    overrides: Collection[ClaimOverride],
    claims: Collection[ClaimResult],
    *,
    review_id: UUID,
    version: int,
    editor: UUID | None,
) -> None:
    """Remember each changed verdict with the claim text, which the decision does not hold."""
    await lock_memory(conn, editor)
    if await is_paused(conn, editor):
        return
    by_id = {item.claim.id: item for item in claims}
    for override in overrides:
        original = by_id.get(override.claim_id)
        if original is None or original.verdict.label == override.label:
            continue
        await conn.execute(
            """
            INSERT INTO editor_precedents
                (editor_account_id, review_id, version, claim_text, ai_label, label, reason)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                editor,
                review_id,
                version,
                original.claim.text,
                original.verdict.label,
                override.label,
                override.reason,
            ),
        )


async def lock_memory(conn: AsyncConnection[Any], editor: UUID | None) -> None:
    """Order changes to one editor's habits until the transaction ends."""
    await conn.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"editor-memory:{editor}",)
    )


async def is_paused(conn: AsyncConnection[Any], editor: UUID | None) -> bool:
    rows = await conn.execute(
        """
        SELECT 1 FROM memory_settings WHERE paused AND editor_account_id IS NOT DISTINCT FROM %s
    """,
        (editor,),
    )
    return await rows.fetchone() is not None


async def _active_habits(conn: AsyncConnection[Any], editor: UUID | None) -> dict[Habit, int]:
    if await is_paused(conn, editor):
        return {}
    cursor = await conn.execute(
        """
        SELECT id, section, category, place, dismissed, total, reviews, active, fades_at
        FROM editor_preferences
        WHERE editor_account_id IS NOT DISTINCT FROM %s
            AND active AND fades_at > clock_timestamp()
        ORDER BY turned_on_at, id
        """,
        (editor,),
    )
    return {Habit(HabitKey(*row[1:4]), *row[4:]): row[0] for row in await cursor.fetchall()}


async def _relearn(conn: AsyncConnection[Any], editor: UUID | None, key: HabitKey) -> None:
    """Apply the learning rules to every signal for this habit, including the one just added."""
    # Signals from two reviews at once must each see the other, whichever commits last.
    await lock_memory(conn, editor)
    cursor = await conn.execute(
        """
        SELECT action, created_at, review_id, version, finding_ref, quote
        FROM editor_signals s
        WHERE editor_account_id IS NOT DISTINCT FROM %s
            AND section = %s AND category = %s AND place = %s
            AND NOT EXISTS (
                SELECT 1 FROM editor_preferences p
                WHERE p.editor_account_id IS NOT DISTINCT FROM s.editor_account_id
                    AND p.section = s.section AND p.category = s.category AND p.place = s.place
                    AND p.forgotten_at >= s.created_at
            )
        ORDER BY created_at, id
        """,
        (editor, key.section, key.category, key.place),
    )
    signals = [Signal(key, *row) for row in await cursor.fetchall()]
    cursor = await conn.execute("SELECT clock_timestamp()")
    now = await cursor.fetchone()
    assert now is not None
    habit = evaluate_habit(key, signals, now[0])
    values = (habit.dismissed, habit.total, habit.reviews, habit.active, habit.fades_at)
    owner = (editor, key.section, key.category, key.place)
    # A habit keeps its start date until it switches off or fades.
    updated = await conn.execute(
        """
        UPDATE editor_preferences SET dismissed = %s, total = %s, reviews = %s,
            turned_on_at = CASE WHEN %s AND NOT (active AND fades_at > clock_timestamp())
                THEN clock_timestamp() ELSE turned_on_at END,
            announced_review_id = CASE WHEN %s AND NOT (active AND fades_at > clock_timestamp())
                THEN NULL ELSE announced_review_id END,
            active = %s, fades_at = %s
        WHERE editor_account_id IS NOT DISTINCT FROM %s
            AND section = %s AND category = %s AND place = %s
        """,
        (*values[:3], habit.active, habit.active, *values[3:], *owner),
    )
    if not habit.active:
        await conn.execute(
            """
            DELETE FROM grouped_findings WHERE preference_id IN (
                SELECT id FROM editor_preferences
                WHERE editor_account_id IS NOT DISTINCT FROM %s
                    AND section = %s AND category = %s AND place = %s
            )
            """,
            owner,
        )
    if updated.rowcount == 0 and habit.dismissed:
        await conn.execute(
            """
            INSERT INTO editor_preferences
                (dismissed, total, reviews, active, fades_at,
                 editor_account_id, section, category, place)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (*values, *owner),
        )


async def backfill_habits(conn: AsyncConnection[Any]) -> None:
    """Earlier versions only stored habits that had crossed the activation threshold."""
    rows = await conn.execute("""
        SELECT DISTINCT s.editor_account_id, s.section, s.category, s.place FROM editor_signals s
        WHERE s.action='dismissed' AND s.category <> 'spelling' AND s.place IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM editor_preferences p
            WHERE p.editor_account_id IS NOT DISTINCT FROM s.editor_account_id
              AND (p.section,p.category,p.place)=(s.section,s.category,s.place))
    """)
    for editor, section, category, place in await rows.fetchall():
        await _relearn(conn, editor, HabitKey(section, category, place))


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
            return list(await _active_habits(conn, editor))

    async def group(
        self,
        review_id: UUID,
        version: int,
        findings: Collection[ReviewFinding],
        *,
        demo_mode: bool,
    ) -> frozenset[str]:
        """Group a draft version's findings by its owner's habits, and remember the result.

        Running it again for the same version replaces the earlier result.
        """
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            editor = None
            if demo_mode:
                cursor = await conn.execute(
                    """
                    SELECT w.editor_account_id FROM reviews r
                    JOIN workspaces w ON w.id = r.workspace_id WHERE r.id = %s
                    """,
                    (review_id,),
                )
                owner = await cursor.fetchone()
                if owner is None or owner[0] is None:
                    return frozenset()  # Guests have no memory
                editor = owner[0]
            await lock_memory(conn, editor)
            habits = await _active_habits(conn, editor)
            ids = {habit.key: preference for habit, preference in habits.items()}
            matches = {ref: ids[key] for ref, key in match_habits(findings, habits).items()}
            await conn.execute(
                "DELETE FROM grouped_findings WHERE review_id = %s AND version = %s",
                (review_id, version),
            )
            await conn.execute(
                "UPDATE editor_preferences SET last_used_at=clock_timestamp() WHERE id=ANY(%s)",
                (list(matches.values()),),
            )
            for ref, preference in matches.items():
                await conn.execute(
                    """
                    INSERT INTO grouped_findings (review_id, version, finding_ref, preference_id)
                    VALUES (%s, %s, %s, %s)
                    """,
                    (review_id, version, ref, preference),
                )
            await conn.execute(
                """
                UPDATE editor_preferences SET announced_review_id = %s, announced_version = %s
                WHERE id = ANY(%s) AND announced_review_id IS NULL
                """,
                (review_id, version, list(matches.values())),
            )
            return frozenset(matches)

    async def grouped_by(
        self, review_id: UUID, version: int, editor: UUID | None
    ) -> list[GroupedFinding]:
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            cursor = await conn.execute(
                f"""
                SELECT g.finding_ref, p.id, p.category, p.place, p.dismissed, p.total,
                    (p.announced_review_id, p.announced_version)
                        IS NOT DISTINCT FROM (g.review_id, g.version)
                {_GROUPED} AND g.review_id = %s AND g.version = %s
                    AND p.editor_account_id IS NOT DISTINCT FROM %s
                ORDER BY g.finding_ref
                """,
                (review_id, version, editor),
            )
            return [GroupedFinding(*row) for row in await cursor.fetchall()]

    async def grouped_refs(self, editor: UUID | None) -> dict[UUID, frozenset[str]]:
        """Grouped findings in the current version of each of the editor's reviews."""
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            cursor = await conn.execute(
                f"""
                SELECT g.review_id, array_agg(g.finding_ref)
                {_GROUPED} AND p.editor_account_id IS NOT DISTINCT FROM %s
                    AND g.version = (SELECT current_version FROM reviews WHERE id = g.review_id)
                GROUP BY g.review_id
                """,
                (editor,),
            )
            return {review: frozenset(refs) for review, refs in await cursor.fetchall()}

    async def forget(self, preference_id: int, editor: UUID | None) -> bool:
        """Switch a habit off and start its count from zero. Its findings are ungrouped."""
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            await lock_memory(conn, editor)
            updated = await conn.execute(
                """
                UPDATE editor_preferences SET active = false, dismissed = 0, total = 0,
                    reviews = 0, last_used_at=NULL, forgotten_at = clock_timestamp()
                WHERE id = %s AND editor_account_id IS NOT DISTINCT FROM %s
                """,
                (preference_id, editor),
            )
            if updated.rowcount == 0:
                return False
            await conn.execute(
                "DELETE FROM grouped_findings WHERE preference_id = %s", (preference_id,)
            )
            await append_event(conn, "memory_forgotten")
            return True

    async def precedents(self, editor: UUID | None, *, excluding: UUID) -> list[Precedent]:
        """The editor's past overrides, leaving out those made in the review being read."""
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            if await is_paused(conn, editor):
                return []
            cursor = await conn.execute(
                """
                SELECT review_id, claim_text, ai_label, label, reason, created_at
                FROM editor_precedents
                WHERE editor_account_id IS NOT DISTINCT FROM %s AND review_id <> %s
                ORDER BY id
                """,
                (editor, excluding),
            )
            return [Precedent(*row) for row in await cursor.fetchall()]

    async def dismissed_by(
        self, review_id: UUID, version: int, editor: UUID | None
    ) -> frozenset[str]:
        return await self._dismissed(
            f"{_CHOICES} AND editor_account_id IS NOT DISTINCT FROM %s ORDER BY finding_ref",
            (review_id, version, editor),
        )

    async def set_aside(self, review_id: UUID, version: int) -> frozenset[str]:
        """Findings the review's owner dismissed or that are grouped. A revision skips both."""
        dismissed = await self._dismissed(f"{_CHOICES} ORDER BY finding_ref", (review_id, version))
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            cursor = await conn.execute(
                f"SELECT g.finding_ref {_GROUPED} AND g.review_id = %s AND g.version = %s",
                (review_id, version),
            )
            return dismissed | {row[0] for row in await cursor.fetchall()}

    async def _dismissed(self, query: LiteralString, values: tuple[object, ...]) -> frozenset[str]:
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            cursor = await conn.execute(query, values)
            return frozenset(
                ref for ref, action in await cursor.fetchall() if action == "dismissed"
            )

    async def saved_preferences(self, editor: UUID | None) -> list[str]:
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            if await is_paused(conn, editor):
                return []
            rows = await conn.execute(
                """
                SELECT wording FROM saved_preferences JOIN preference_cards USING (message_id)
                WHERE editor_account_id IS NOT DISTINCT FROM %s
                GROUP BY wording ORDER BY max(saved_at) DESC, wording LIMIT 50
            """,
                (editor,),
            )
            return [row[0] for row in await rows.fetchall()]

    async def paused(self, editor: UUID | None) -> bool:
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            return await is_paused(conn, editor)

    async def mark_used(
        self, editor: UUID | None, saved: list[str], habits: list[HabitKey]
    ) -> None:
        """Only count items actually included in the assistant context."""
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            await lock_memory(conn, editor)
            if await is_paused(conn, editor):
                return
            if saved:
                await conn.execute(
                    """
                    UPDATE saved_preferences s SET last_used_at=clock_timestamp()
                    FROM preference_cards c WHERE c.message_id=s.message_id
                    AND c.editor_account_id IS NOT DISTINCT FROM %s AND s.wording=ANY(%s)
                """,
                    (editor, saved),
                )
            for key in habits:
                await conn.execute(
                    """
                    UPDATE editor_preferences SET last_used_at=clock_timestamp()
                    WHERE editor_account_id IS NOT DISTINCT FROM %s AND active
                    AND section=%s AND category=%s AND place=%s
                """,
                    (editor, key.section, key.category, key.place),
                )

    async def overview(self, editor: UUID | None) -> dict[str, object]:
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            await lock_memory(conn, editor)
            async with conn.cursor(row_factory=dict_row) as cur:
                await cur.execute(
                    """
                    SELECT s.message_id AS id,s.wording,s.saved_at,s.last_used_at,m.review_id
                    FROM saved_preferences s JOIN preference_cards c USING (message_id)
                    JOIN assistant_messages m ON m.id=c.message_id
                    WHERE c.editor_account_id IS NOT DISTINCT FROM %s ORDER BY s.saved_at DESC
                """,
                    (editor,),
                )
                saved = await cur.fetchall()
                await cur.execute(
                    """
                    SELECT id,section,category,place,dismissed,total,reviews,last_used_at,
                        active AND fades_at > clock_timestamp() AS active
                    FROM editor_preferences WHERE editor_account_id IS NOT DISTINCT FROM %s
                    AND total>0 ORDER BY active DESC,id DESC
                """,
                    (editor,),
                )
                habits = await cur.fetchall()
                await cur.execute(
                    """
                    SELECT id,review_id,claim_text,ai_label,label,reason,created_at
                    FROM editor_precedents WHERE editor_account_id IS NOT DISTINCT FROM %s
                    ORDER BY id DESC
                """,
                    (editor,),
                )
                overrides = await cur.fetchall()
            return dict(
                paused=await is_paused(conn, editor),
                saved=saved,
                habits=habits,
                overrides=overrides,
            )

    async def counts(self) -> dict[str, int]:
        async with (
            await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn,
            conn.cursor(row_factory=dict_row) as cur,
        ):
            await cur.execute("""
                    SELECT (SELECT count(*) FROM saved_preferences s JOIN preference_cards c
                        USING(message_id) WHERE c.editor_account_id IS NOT NULL) AS saved,
                    (SELECT count(*) FROM editor_preferences
                        WHERE editor_account_id IS NOT NULL AND total>0) AS habits,
                    (SELECT count(*) FROM editor_precedents
                        WHERE editor_account_id IS NOT NULL) AS overrides
                """)
            row = await cur.fetchone()
            assert row is not None
            return row

    async def set_paused(self, editor: UUID | None, paused: bool) -> None:
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            await lock_memory(conn, editor)
            if await is_paused(conn, editor) == paused:
                return
            await conn.execute(
                """
                INSERT INTO memory_settings(editor_account_id,paused) VALUES (%s,%s)
                ON CONFLICT (editor_account_id) DO UPDATE
                SET paused=excluded.paused,changed_at=clock_timestamp()
            """,
                (editor, paused),
            )
            await append_event(conn, "memory_paused" if paused else "memory_resumed")

    async def remove(
        self, editor: UUID | None, kind: Literal["saved", "overrides"], item_id: int
    ) -> bool:
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            await lock_memory(conn, editor)
            if kind == "saved":
                result = await conn.execute(
                    """
                    DELETE FROM preference_cards c USING saved_preferences s
                    WHERE c.editor_account_id IS NOT DISTINCT FROM %s
                    AND c.message_id=s.message_id AND s.message_id=%s
                """,
                    (editor, item_id),
                )
            else:
                result = await conn.execute(
                    """
                    DELETE FROM editor_precedents
                    WHERE editor_account_id IS NOT DISTINCT FROM %s AND id=%s
                """,
                    (editor, item_id),
                )
            if not result.rowcount:
                return False
            await append_event(conn, "memory_forgotten")
            return True

    async def clear(self, editor: UUID | None) -> None:
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            await lock_memory(conn, editor)
            # Block late revision jobs from re-learning pre-deletion send-backs.
            await conn.execute(
                """
                INSERT INTO memory_settings(editor_account_id) VALUES (%s)
                ON CONFLICT (editor_account_id) DO UPDATE SET changed_at=clock_timestamp()
            """,
                (editor,),
            )
            for table in (
                "editor_signals",
                "editor_preferences",
                "editor_precedents",
                "preference_cards",
            ):
                await conn.execute(
                    sql.SQL(
                        "DELETE FROM {} WHERE editor_account_id IS NOT DISTINCT FROM %s"
                    ).format(sql.Identifier(table)),
                    (editor,),
                )
            await append_event(conn, "memory_deleted")
