"""Exercise exact keys and citation recovery with scripted models and no database."""

import pytest

from app.agents.verifier import Verifier
from app.cache.retrieval import CachedRetriever
from app.cache.storage import CacheTable, PostgresCache
from app.cache.verdicts import VerdictCache
from app.models.fact_check import Claim
from app.retrieval.base import Passage, Retriever
from app.retrieval.corpus import Corpus, Document
from app.workflows.fact_check_graph import build_claim_graph
from tests.fakes import FakeAnswer, FakeLLM
from tests.test_api import make_settings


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


async def test_retrieval_cache_preserves_scores_and_separates_index_versions() -> None:
    document = paper()
    inner = CountingRetriever(document)
    cache = MemoryCache()
    revision = "index-v1"

    async def index_version() -> str:
        return revision

    retriever = CachedRetriever(
        inner, Corpus([document]), cache, settings_key="settings", index_version=index_version
    )
    first = await retriever.search("  trial supports  ", k=2)
    assert await retriever.search("trial supports", k=2) == first
    assert inner.searches == [("trial supports", 2)]

    await retriever.search("Trial supports", k=2)
    await retriever.search("trial supports", k=1)
    revision = "index-v2"
    await retriever.search("trial supports", k=2)
    changed_settings = CachedRetriever(
        inner, Corpus([document]), cache, settings_key="changed", index_version=index_version
    )
    await changed_settings.search("trial supports", k=2)
    assert len(inner.searches) == 5


_ACCEPTED_ANSWERS: list[FakeAnswer] = [
    {
        "label": "supported",
        "sentence_numbers": [2],
        "explanation": "The trial supports the claim.",
        "confidence": 0.95,
    },
    {"holds": True, "evidence_sentences": [1], "reason": "The evidence supports the claim."},
]


def claim(text: str, *, claim_id: str = "c1") -> Claim:
    return Claim(id=claim_id, text=text, source_sentence=f"Draft sentence for {claim_id}.")


async def test_verdict_cache_requires_same_claim_evidence_model_and_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    retriever = CountingRetriever(paper())
    llm = FakeLLM(_ACCEPTED_ANSWERS * 5)
    store = MemoryCache()
    settings = make_settings()
    cache = VerdictCache(store, settings)
    graph = build_claim_graph(llm, retriever, verdict_cache=cache)
    original = claim("This is the claim.")
    first = await graph.ainvoke({"claim": original})

    repeated = claim("  This is the claim. ", claim_id="c9")
    hit = await graph.ainvoke({"claim": repeated})
    [reused] = hit["results"]
    assert reused.claim == repeated
    assert reused.verdict == first["results"][0].verdict
    [citation] = reused.verdict.citations
    assert (citation.doc_id, citation.sentence_index, citation.text) == (
        "paper",
        1,
        "The trial supports the claim.",
    )
    assert len(llm.calls) == 2

    await graph.ainvoke({"claim": claim("This is not the claim.")})
    retriever.document = paper("The updated trial supports the claim.")
    with_updated_evidence = await graph.ainvoke({"claim": original})
    assert with_updated_evidence["results"][0].verdict.citations[0].text.startswith("The updated")

    different_model = settings.model_copy(update={"ollama_strong_model": "another-model"})
    model_graph = build_claim_graph(
        llm, retriever, verdict_cache=VerdictCache(store, different_model)
    )
    await model_graph.ainvoke({"claim": original})

    monkeypatch.setattr(Verifier, "prompt_version", "test-new-version")
    prompt_graph = build_claim_graph(llm, retriever, verdict_cache=cache)
    await prompt_graph.ainvoke({"claim": original})
    assert len(llm.calls) == 10


async def test_unproven_verdict_is_not_reused() -> None:
    llm = FakeLLM(
        [
            _ACCEPTED_ANSWERS[0],
            {"holds": False, "evidence_sentences": [], "reason": "The proof does not hold."},
            *_ACCEPTED_ANSWERS,
        ]
    )
    graph = build_claim_graph(
        llm,
        CountingRetriever(paper()),
        max_retries=0,
        verdict_cache=VerdictCache(MemoryCache(), make_settings()),
    )
    original = claim("This is the claim.")
    first = await graph.ainvoke({"claim": original})
    second = await graph.ainvoke({"claim": original})
    assert first["results"][0].needs_review
    assert second["results"][0].verdict.label == "supported"
    assert len(llm.calls) == 4
