from app.cache.storage import CacheTable, PostgresCache
from app.models.fact_check import Claim
from app.retrieval.base import Passage, Retriever
from app.retrieval.corpus import Document


class MemoryCache(PostgresCache):
    def __init__(self) -> None:
        super().__init__("unused")
        self.rows: dict[tuple[CacheTable, str], object] = {}

    async def get(self, table: CacheTable, key: str) -> object | None:
        return self.rows.get((table, key))

    async def put(self, table: CacheTable, key: str, value: object, ttl_seconds: int) -> None:
        assert ttl_seconds > 0
        self.rows.setdefault((table, key), value)


class CountingRetriever(Retriever):
    def __init__(self, document: Document) -> None:
        self.document = document
        self.searches: list[tuple[str, int]] = []

    async def search(self, query: str, k: int = 3) -> list[Passage]:
        self.searches.append((query, k))
        return [Passage(document=self.document, score=1.25)]


def paper(text: str = "The trial supports the claim.") -> Document:
    return Document(doc_id="paper", title="Study", sentences=["Background.", text])


def claim(text: str, *, claim_id: str = "c1") -> Claim:
    return Claim(id=claim_id, text=text, source_sentence=f"Draft sentence for {claim_id}.")
