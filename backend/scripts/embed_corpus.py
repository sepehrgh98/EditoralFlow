"""Embed the SciFact corpus and publish its index in Qdrant."""

import argparse
import asyncio
import os
from collections.abc import Sequence
from itertools import batched
from pathlib import Path
from typing import Protocol, cast
from uuid import NAMESPACE_URL, uuid4, uuid5

from qdrant_client import AsyncQdrantClient, models

from app.core.config import DEFAULT_CORPUS_PATH, DEFAULT_EMBEDDING_MODEL, DEFAULT_QDRANT_URL
from app.retrieval.corpus import Corpus, Document, load_corpus
from app.retrieval.embeddings import Embedder
from app.retrieval.vector import collection_name


class DocumentEmbedder(Protocol):
    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...


async def index_corpus(
    client: AsyncQdrantClient, corpus: Corpus, embedder: DocumentEmbedder, collection: str
) -> None:
    """Replace the search alias only after all batches have been written."""
    batches = batched(corpus, 128)
    first = next(batches, ())
    if not first:
        raise ValueError("Cannot index an empty corpus")
    first_points = await asyncio.to_thread(embed_batch, first, embedder)
    staging = f"{collection}__{uuid4().hex}"
    await client.create_collection(
        staging,
        vectors_config=models.VectorParams(
            size=len(cast(list[float], first_points[0].vector)), distance=models.Distance.COSINE
        ),
    )
    try:
        await client.upsert(staging, points=first_points, wait=True)
        for batch in batches:
            points = await asyncio.to_thread(embed_batch, batch, embedder)
            await client.upsert(staging, points=points, wait=True)
        previous = next(
            (
                alias.collection_name
                for alias in (await client.get_aliases()).aliases
                if alias.alias_name == collection
            ),
            None,
        )
    except BaseException:
        await client.delete_collection(staging)
        raise

    # If this request times out, Qdrant may have applied it. Keep the staged collection
    # so a successfully published alias never points to a deleted index.
    await client.update_collection_aliases(
        [
            models.DeleteAliasOperation(delete_alias=models.DeleteAlias(alias_name=collection)),
            models.CreateAliasOperation(
                create_alias=models.CreateAlias(collection_name=staging, alias_name=collection)
            ),
        ]
    )
    if previous is not None:
        await client.delete_collection(previous)


def embed_batch(
    documents: Sequence[Document], embedder: DocumentEmbedder
) -> list[models.PointStruct]:
    vectors = embedder.embed_documents([f"{doc.title} {doc.text}" for doc in documents])
    return [
        models.PointStruct(
            id=str(uuid5(NAMESPACE_URL, f"scifact:{doc.doc_id}")),
            vector=vector,
            payload={"doc_id": doc.doc_id},
        )
        for doc, vector in zip(documents, vectors, strict=True)
    ]


async def run(url: str, model_name: str, corpus_path: Path) -> None:
    corpus = load_corpus(corpus_path)
    client = AsyncQdrantClient(location=url)
    try:
        collection = collection_name(model_name)
        await index_corpus(client, corpus, Embedder(model_name), collection)
        print(f"Indexed {len(corpus):,} papers in {collection}")
    finally:
        await client.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=os.getenv("QDRANT_URL", DEFAULT_QDRANT_URL))
    parser.add_argument("--model", default=os.getenv("EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL))
    parser.add_argument(
        "--corpus", type=Path, default=os.getenv("CORPUS_PATH", DEFAULT_CORPUS_PATH)
    )
    args = parser.parse_args()
    asyncio.run(run(args.url, args.model, args.corpus))


if __name__ == "__main__":
    main()
