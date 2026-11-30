from qdrant_client import AsyncQdrantClient

from app.retrieval.corpus import Corpus, Document
from app.retrieval.embeddings import DEFAULT_EMBEDDING_MODEL
from app.retrieval.vector import VectorRetriever, collection_name
from scripts.embed_corpus import index_corpus
from tests.fakes import FakeEmbedder


async def test_vector_search_and_index_replacement() -> None:
    first = Document(doc_id="first", title="First paper", sentences=["The first abstract."])
    second = Document(doc_id="second", title="Second paper", sentences=["The second abstract."])
    corpus = Corpus([first, second])
    fake = FakeEmbedder(
        {
            "First paper The first abstract.": [1.0, 0.0],
            "Second paper The second abstract.": [0.0, 1.0],
            "a claim": [0.1, 1.0],
        }
    )
    name = collection_name(DEFAULT_EMBEDDING_MODEL)
    assert name == "scifact__bge-small-en-v1.5"
    client = AsyncQdrantClient(":memory:")
    try:
        await index_corpus(client, corpus, fake, name)
        retriever = VectorRetriever(corpus, fake, client, name)

        results = await retriever.search("a claim", k=2)
        assert [hit.document for hit in results] == [second, first]
        assert results[0].score > results[1].score
        assert [hit.document for hit in await retriever.search("a claim", k=1)] == [second]
        assert await retriever.search(" ") == []
        assert await retriever.search("a claim", k=0) == []

        await index_corpus(client, Corpus([first]), fake, name)
        assert [hit.document for hit in await retriever.search("a claim")] == [first]
        assert len((await client.get_collections()).collections) == 1
    finally:
        await client.close()
