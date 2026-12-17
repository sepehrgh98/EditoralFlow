"""Benchmark all Phase 3 retrieval configurations without an LLM."""

import asyncio
import json
from uuid import uuid4

from app.core.config import DEFAULT_RERANKER_MODEL, RetrieverMode, Settings
from app.retrieval.corpus import load_corpus
from app.retrieval.factory import build_retriever
from evals.__main__ import git_revision
from evals.core.datasets import load_scifact_dev
from evals.core.progress import progress_callback
from evals.core.report import RESULTS_DIR
from evals.runners.retrieval import RetrievalResult, evaluate_retrieval

CONFIGURATIONS: tuple[tuple[str, RetrieverMode, str], ...] = (
    ("bm25", "bm25", DEFAULT_RERANKER_MODEL),
    ("vector", "vector", DEFAULT_RERANKER_MODEL),
    ("hybrid", "hybrid", DEFAULT_RERANKER_MODEL),
    ("bm25_rerank", "bm25_rerank", DEFAULT_RERANKER_MODEL),
    ("hybrid_rerank", "hybrid_rerank", DEFAULT_RERANKER_MODEL),
    ("hybrid_rerank (BGE)", "hybrid_rerank", "BAAI/bge-reranker-base"),
)


def progress(stage: str, completed: int, total: int, result: dict[str, object] | None) -> None:
    if completed % 50 == 0 or completed == total:
        print(f"  {completed}/{total} claims", flush=True)


def table_row(name: str, result: RetrievalResult) -> str:
    metrics = result["metrics"]
    return (
        f"| {name} | {metrics['recall@1']:.1%} | {metrics['recall@3']:.1%} | "
        f"{metrics['recall@10']:.1%} | {metrics['mrr']:.4f} | {result['mean_search_ms']:.1f} ms |"
    )


async def run_ablation() -> None:
    settings = Settings(llm_provider="ollama")
    corpus = load_corpus(settings.corpus_path)
    claims = load_scifact_dev()
    results: dict[str, RetrievalResult] = {}
    callback = progress_callback.set(progress)
    try:
        for name, mode, reranker in CONFIGURATIONS:
            print(f"Running {name}", flush=True)
            row_settings = settings.model_copy(
                update={"retriever": mode, "reranker_model": reranker}
            )
            async with build_retriever(row_settings, corpus) as retriever:
                result = await evaluate_retrieval(retriever, claims)
            results[name] = result
            print(table_row(name, result), flush=True)
    finally:
        progress_callback.reset(callback)

    scorecard = {
        "dataset": "scifact-dev",
        "git_commit": git_revision(),
        "embedding_model": settings.embedding_model,
        "rerank_candidates": settings.rerank_candidates,
        "reranker_models": {
            name: model for name, mode, model in CONFIGURATIONS if mode.endswith("_rerank")
        },
        "rows": results,
    }
    path = RESULTS_DIR / "ablation" / f"{uuid4().hex}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(scorecard, indent=2) + "\n", encoding="utf-8")
    print(f"Scorecard: {path}")


if __name__ == "__main__":
    asyncio.run(run_ablation())
