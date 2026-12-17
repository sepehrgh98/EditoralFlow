"""Postgres chat history, with each completed question and answer saved together."""

from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import class_row
from psycopg.types.json import Jsonb

from app.connectors.proposals import ConnectorProposals
from app.memory.context import valid_quote
from app.models.assistant import AssistantAnswer, AssistantExchange, PreferenceCard
from app.security.audit import append_event
from app.storage.memory import is_paused, lock_memory


class AssistantRepository:
    def __init__(self, database_url: str, proposals: ConnectorProposals | None = None) -> None:
        self._database_url = database_url
        self._proposals = proposals

    async def list_messages(self, review_id: UUID) -> list[AssistantExchange]:
        async with (
            await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn,
            conn.cursor(row_factory=class_row(AssistantExchange)) as cursor,
        ):
            await cursor.execute(
                """
                SELECT id, question, response, created_at
                FROM assistant_messages WHERE review_id = %s ORDER BY id
                """,
                (review_id,),
            )
            return await cursor.fetchall()

    async def save_message(
        self,
        review_id: UUID,
        question: str,
        response: AssistantAnswer,
        *,
        version: int,
        editor: UUID | None = None,
    ) -> AssistantExchange:
        async with (
            await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn,
            conn.cursor(row_factory=class_row(AssistantExchange)) as cursor,
        ):
            await cursor.execute(
                """
                INSERT INTO assistant_messages (review_id, question, response)
                VALUES (%s, %s, %s)
                RETURNING id, question, response, created_at
                """,
                (review_id, question, Jsonb(response.model_dump(mode="json"))),
            )
            message = await cursor.fetchone()
            assert message is not None
            await append_event(conn, "assistant_question", review_id=review_id, version=version)
            quote = response.suggestion
            if quote:
                await lock_memory(conn, editor)
            if quote and valid_quote(quote, question) and not await is_paused(conn, editor):
                await conn.execute(
                    """INSERT INTO preference_cards
                    (message_id, editor_account_id, quote_start, quote_length)
                    VALUES (%s,%s,%s,%s)""",
                    (message.id, editor, question.index(quote), len(quote)),
                )
                message.preference = PreferenceCard(quote=quote)
            if self._proposals is not None:
                message.proposals = [
                    await self._proposals.create(conn, message.id, review_id, version, draft)
                    for draft in response.proposal_drafts
                ]
            return message

    async def load_cards(
        self, review_id: UUID, editor: UUID | None, history: list[AssistantExchange]
    ) -> None:
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            rows = await conn.execute(
                """
                SELECT c.message_id, quote_start, quote_length, s.message_id IS NOT NULL
                FROM preference_cards c JOIN assistant_messages m ON m.id=c.message_id
                LEFT JOIN saved_preferences s USING (message_id)
                WHERE m.review_id=%s AND c.editor_account_id IS NOT DISTINCT FROM %s
            """,
                (review_id, editor),
            )
            messages = {m.id: m for m in history}
            for mid, start, length, saved in await rows.fetchall():
                if message := messages.get(mid):
                    message.preference = PreferenceCard(
                        quote=message.question[start : start + length], remembered=saved
                    )

    async def change_card(
        self, review_id: UUID, message_id: int, editor: UUID | None, action: str
    ) -> PreferenceCard | None:
        async with await AsyncConnection.connect(self._database_url, connect_timeout=5) as conn:
            await lock_memory(conn, editor)
            if await is_paused(conn, editor):
                return None
            rows = await conn.execute(
                """
                SELECT question,quote_start,quote_length FROM preference_cards c
                JOIN assistant_messages m ON c.message_id=m.id
                WHERE m.review_id=%s AND c.message_id=%s
                  AND c.editor_account_id IS NOT DISTINCT FROM %s FOR UPDATE OF c
            """,
                (review_id, message_id, editor),
            )
            row = await rows.fetchone()
            if not row:
                return None
            question, start, length = row
            quote = question[start : start + length]
            if len(quote) != length or not valid_quote(quote, question):
                return None
            if action == "remember":
                await conn.execute(
                    """INSERT INTO saved_preferences(message_id,wording)
                    VALUES (%s,%s) ON CONFLICT DO NOTHING""",
                    (message_id, quote),
                )
            else:
                deleted = await conn.execute(
                    """DELETE FROM preference_cards WHERE message_id=%s
                    AND EXISTS (SELECT 1 FROM saved_preferences WHERE message_id=%s) = %s""",
                    (message_id, message_id, action == "undo"),
                )
                if not deleted.rowcount:
                    return None
                if action == "undo":
                    await append_event(conn, "memory_forgotten")
            return PreferenceCard(quote=quote, remembered=action == "remember")
