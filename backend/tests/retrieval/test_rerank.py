from app.retrieval.base import Passage, Retriever
from app.retrieval.corpus import Document
from app.retrieval.rerank import RerankingRetriever
from tests.support.fakes import FakeReranker


class CandidateRetriever(Retriever):
    def __init__(self, passages: list[Passage]) -> None:
        self.passages = passages
        self.limits: list[int] = []

    async def search(self, query: str, k: int = 3) -> list[Passage]:
        self.limits.append(k)
        return self.passages[:k]


async def test_reranker_orders_candidates_by_new_score_and_preserves_ties() -> None:
    documents = [
        Document(doc_id=str(i), title=f"Title {i}", sentences=[f"Sentence {i}."]) for i in range(4)
    ]
    inner = CandidateRetriever(
        [Passage(document=document, score=100 - i) for i, document in enumerate(documents)]
    )
    pairs = [("claim", f"Title {i} Sentence {i}.") for i in range(3)]
    fake = FakeReranker(dict(zip(pairs, [-1.0, 2.0, 2.0], strict=True)))
    reranked = RerankingRetriever(inner, fake, candidates=3)

    results = await reranked.search("claim", k=2)

    assert [hit.document for hit in results] == documents[1:3]
    assert [hit.score for hit in results] == [2.0, 2.0]
    assert inner.limits == [3]
    assert fake.calls == [pairs]


async def test_reranker_skips_scoring_without_candidates() -> None:
    inner = CandidateRetriever([])
    fake = FakeReranker({})
    reranked = RerankingRetriever(inner, fake)

    assert await reranked.search("claim") == []
    assert await reranked.search(" ") == []
    assert await reranked.search("claim", k=0) == []
    assert inner.limits == [20]
    assert not fake.calls
