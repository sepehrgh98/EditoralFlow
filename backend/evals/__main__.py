"""Run EditoralFlow's offline evaluation tools."""

import argparse
import asyncio
import subprocess
from collections import Counter
from pathlib import Path

from langsmith import tracing_context

from app.agents.verifier import Verifier
from app.core.config import DEFAULT_CORPUS_PATH, Settings
from app.llm.base import LLMError
from app.llm.factory import build_llm_client
from app.retrieval.bm25 import BM25Retriever
from app.retrieval.corpus import CorpusError, load_corpus
from evals.datasets import DEV_PATH, SciFactClaim, load_scifact_dev, select_dev100
from evals.report import RetrievalScorecard, write_scorecard
from evals.runners.retrieval import evaluate_retrieval
from evals.runners.verifier import evaluate_verifier


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("datasets", help="show SciFact dev and dev-100 label counts")
    run = commands.add_parser("run", help="run an evaluation")
    evaluations = run.add_subparsers(dest="evaluation", required=True)
    evaluations.add_parser("retrieval", help="score BM25 on the full SciFact dev split")
    verifier = evaluations.add_parser("verifier", help="score verdicts and citations on dev-100")
    verifier.add_argument("--limit", type=int, choices=range(1, 101), metavar="1..100")
    args = parser.parse_args(argv)

    try:
        dev = load_scifact_dev()
        if args.command == "run" and args.evaluation == "retrieval":
            run_retrieval(dev)
            return
        dev100 = select_dev100(dev)
        if args.command == "run":
            run_verifier(dev100[: args.limit])
            return
    except FileNotFoundError as exc:
        hint = " Run `make data` to install SciFact." if exc.filename == str(DEV_PATH) else ""
        parser.error(f"{exc}.{hint}")
    except (CorpusError, LLMError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))

    print(
        f"{'Dataset':<12} {'Total':>5} {'supported':>10} "
        f"{'contradicted':>13} {'not_enough_info':>16}"
    )
    for name, claims in (("dev", dev), ("dev-100", dev100)):
        counts = Counter(claim.label for claim in claims)
        print(
            f"{name:<12} {len(claims):>5} {counts['supported']:>10} "
            f"{counts['contradicted']:>13} {counts['not_enough_info']:>16}"
        )


def git_revision() -> str:
    return subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parent, text=True
    ).strip()


def run_retrieval(claims: list[SciFactClaim]) -> None:
    git_commit = git_revision()
    result = asyncio.run(evaluate_retrieval(BM25Retriever(load_corpus()), claims))
    scorecard: RetrievalScorecard = {
        "dataset": "scifact-dev",
        "retriever": "bm25",
        "git_commit": git_commit,
        **result,
    }
    path = write_scorecard(scorecard)
    print(f"SciFact dev / BM25 ({result['claims_scored']} of {len(claims)} claims scored)")
    for name, value in result["metrics"].items():
        print(f"{name}: {value:.4f}")
    print(f"Scorecard: {path}")


def run_verifier(claims: list[SciFactClaim]) -> None:
    settings = Settings(ollama_temperature=0, ollama_seed=42)
    corpus = load_corpus(DEFAULT_CORPUS_PATH)
    verifier = Verifier(build_llm_client(settings))
    local = settings.llm_provider == "ollama"
    model = settings.ollama_strong_model if local else settings.anthropic_strong_model
    git_commit = git_revision()
    with tracing_context(enabled=False):
        result = asyncio.run(
            evaluate_verifier(
                verifier, BM25Retriever(corpus), corpus, claims, top_k=settings.fact_check_top_k
            )
        )
    path = write_scorecard(
        {
            "dataset": "scifact-dev-100",
            "sample_size": len(claims),
            "git_commit": git_commit,
            "retriever": "bm25",
            "top_k": settings.fact_check_top_k,
            "provider": settings.llm_provider,
            "model": model,
            "prompt_version": verifier.prompt_version,
            "temperature": settings.ollama_temperature if local else None,
            "seed": settings.ollama_seed if local else None,
            **result,
        }
    )
    print(f"Verifier scorecard ({len(claims)} claims): {path}")


if __name__ == "__main__":
    main()
