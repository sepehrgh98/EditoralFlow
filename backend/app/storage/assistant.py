"""Postgres chat history, with each completed question and answer saved together."""

from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import class_row
from psycopg.types.json import Jsonb

from app.connectors.proposals import ConnectorProposals
from app.models.assistant import AssistantAnswer, AssistantExchange
from app.security.audit import append_event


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
        self, review_id: UUID, question: str, response: AssistantAnswer, *, version: int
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
            if self._proposals is not None:
                message.proposals = [
                    await self._proposals.create(conn, message.id, review_id, version, draft)
                    for draft in response.proposal_drafts
                ]
            return message
