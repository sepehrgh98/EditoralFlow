import asyncio

import pytest

from app.retrieval.base import Passage, Retriever
from app.retrieval.corpus import Document
from app.retrieval.fusion import HybridRetriever, reciprocal_rank_fusion


def _passages(doc_ids: str) -> list[Passage]:
    return [
        Passage(document=Document(doc_id=doc_id, title=doc_id, sentences=[]), score=100 - rank)
        for rank, doc_id in enumerate(doc_ids)
    ]


def test_fusion_matches_phase_design_example() -> None:
    keyword = _passages("ADB")
    vector = _passages("CEBFGHIA")

    results = reciprocal_rank_fusion([keyword, vector])

    assert [hit.document.doc_id for hit in results[:3]] == ["B", "A", "C"]
    assert [hit.score for hit in results[:3]] == pytest.approx(
        [1 / 63 + 1 / 63, 1 / 61 + 1 / 68, 1 / 61]
    )


def test_fusion_counts_each_paper_once_per_ranking_and_keeps_stable_ties() -> None:
    results = reciprocal_rank_fusion([_passages("AA"), _passages("B"), []], k=0)

    assert [hit.document.doc_id for hit in results] == ["A", "B"]
    assert [hit.score for hit in results] == [1, 1]
    assert reciprocal_rank_fusion([]) == []


async def test_hybrid_search_runs_both_retrievers_concurrently() -> None:
    keyword_started = asyncio.Event()
    vector_started = asyncio.Event()

    class FakeRetriever(Retriever):
        def __init__(self, ranking: str, started: asyncio.Event, peer: asyncio.Event) -> None:
            self.ranking = ranking
            self.started = started
            self.peer = peer

        async def search(self, query: str, k: int = 3) -> list[Passage]:
            assert query == "claim"
            assert k == 20
            self.started.set()
            await self.peer.wait()
            return _passages(self.ranking)

    hybrid = HybridRetriever(
        FakeRetriever("AB", keyword_started, vector_started),
        FakeRetriever("CB", vector_started, keyword_started),
    )

    results = await asyncio.wait_for(hybrid.search("claim", k=1), timeout=2)

    assert [hit.document.doc_id for hit in results] == ["B"]
    assert await hybrid.search("claim", k=0) == []
    assert await hybrid.search(" ") == []
