"""Read retained precedents in time order. Only aggregate counts leave the process."""

import asyncio
import json
import os
from collections import defaultdict
from collections.abc import Callable, Sequence
from uuid import UUID

from psycopg import AsyncConnection

from app.memory.precedents import Precedent, PrecedentFinder
from app.retrieval.rerank import CrossEncoderReranker


async def replay(
    rows: Sequence[tuple[UUID | None, Precedent]], build: Callable[[], PrecedentFinder]
) -> dict[str, int | float | None]:
    histories: dict[UUID | None, list[Precedent]] = defaultdict(list)
    eligible = shown = 0
    finder = None
    for editor, item in sorted(rows, key=lambda row: row[1].created_at):
        prior = [
            p
            for p in histories[editor]
            if p.review_id != item.review_id and p.created_at < item.created_at
        ]
        if prior:
            eligible += 1
            if finder is None:
                finder = build()
            shown += await finder.find(item.claim_text, prior) is not None
        histories[editor].append(item)
    return {
        "overrides": len(rows),
        "eligible": eligible,
        "hints": shown,
        "hint_rate": shown / eligible if eligible else None,
    }


async def main() -> None:
    async with await AsyncConnection.connect(os.environ["DATABASE_URL"]) as conn:
        await conn.execute("SET TRANSACTION READ ONLY")
        cursor = await conn.execute("""
            SELECT editor_account_id,review_id,claim_text,ai_label,label,created_at
            FROM editor_precedents ORDER BY created_at,id
        """)
        rows = [
            (editor, Precedent(review, text, ai, label, "", at))
            for editor, review, text, ai, label, at in await cursor.fetchall()
        ]
    print(json.dumps(await replay(rows, lambda: PrecedentFinder(CrossEncoderReranker()))))


if __name__ == "__main__":
    asyncio.run(main())
