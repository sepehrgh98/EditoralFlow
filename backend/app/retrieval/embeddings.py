"""Local embeddings for paper text and retrieval queries."""

from collections.abc import Sequence

from app.core.config import DEFAULT_EMBEDDING_MODEL

BGE_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


class Embedder:
    """Encode documents and queries as normalized vectors on the CPU."""

    def __init__(self, model_name: str = DEFAULT_EMBEDDING_MODEL) -> None:
        try:
            from sentence_transformers import SentenceTransformer  # pyright: ignore[reportMissingImports]
        except ModuleNotFoundError as exc:
            if exc.name != "sentence_transformers":
                raise
            raise RuntimeError(
                "Install the embeddings extra with uv sync --extra embeddings."
            ) from exc

        self.model_name = model_name
        self._model = SentenceTransformer(model_name, device="cpu")

    def embed_documents(self, texts: Sequence[str], *, batch_size: int = 32) -> list[list[float]]:
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        if not texts:
            return []

        vectors = self._model.encode(
            list(texts), batch_size=batch_size, normalize_embeddings=True, show_progress_bar=False
        )
        return vectors.tolist()

    def embed_query(self, query: str) -> list[float]:
        return self.embed_documents([BGE_QUERY_PREFIX + query])[0]
