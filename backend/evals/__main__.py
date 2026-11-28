"""Run EditoralFlow's offline evaluation tools."""

import argparse
import asyncio
import subprocess
from collections import Counter
from pathlib import Path

from langsmith import tracing_context

from app.agents.claim_extractor import ClaimExtractor
from app.agents.grammar import GrammarAgent
from app.agents.verifier import Verifier
from app.core.config import DEFAULT_CORPUS_PATH, Settings
from app.llm.base import LLMError
from app.llm.factory import build_llm_client
from app.retrieval.bm25 import BM25Retriever
from app.retrieval.corpus import CorpusError, load_corpus
from app.workflows.fact_check_graph import build_fact_check_graph
from evals.datasets import (
    DEV_PATH,
    GrammarCase,
    Paragraph,
    SciFactClaim,
    load_grammar_cases,
    load_paragraphs,
    load_scifact_dev,
    select_dev100,
)
from evals.judge import PROMPT_VERSION as JUDGE_PROMPT_VERSION
from evals.judge import ClaimJudge, check_judge
from evals.report import RetrievalScorecard, write_scorecard
from evals.runners.end_to_end import evaluate_end_to_end
from evals.runners.extraction import evaluate_extraction
from evals.runners.grammar import evaluate_grammar
from evals.runners.retrieval import evaluate_retrieval
from evals.runners.verifier import evaluate_verifier


def positive_limit(text: str) -> int:
    limit = int(text)
    if limit < 1:
        raise argparse.ArgumentTypeError("limit must be positive")
    return limit


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("datasets", help="show SciFact dev and dev-100 label counts")
    run = commands.add_parser("run", help="run an evaluation")
    evaluations = run.add_subparsers(dest="evaluation", required=True)
    evaluations.add_parser("retrieval", help="score BM25 on the full SciFact dev split")
    verifier = evaluations.add_parser("verifier", help="score verdicts and citations on dev-100")
    verifier.add_argument("--limit", type=int, choices=range(1, 101), metavar="1..100")
    for name, description in (
        ("extraction", "score claim extraction on SciFact paragraphs"),
        ("e2e", "score the full fact-check graph on SciFact paragraphs"),
        ("grammar", "score the grammar agent on sentences with planted edits"),
    ):
        evaluation = evaluations.add_parser(name, help=description)
        evaluation.add_argument("--limit", type=positive_limit, metavar="N")
    commands.add_parser("check-judge", help="compare the claim judge with 20 hand-labeled pairs")
    args = parser.parse_args(argv)

    try:
        if args.command == "check-judge":
            run_judge_check()
            return
        if args.command == "run" and args.evaluation == "grammar":
            run_grammar(load_grammar_cases()[: args.limit])
            return
        dev = load_scifact_dev()
        if args.command == "run" and args.evaluation in ("extraction", "e2e"):
            run_paragraph_eval(args.evaluation, load_paragraphs(dev)[: args.limit])
            return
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


def paragraph_model_config(settings: Settings) -> dict[str, object]:
    local = settings.llm_provider == "ollama"
    return {
        "provider": settings.llm_provider,
        "strong_model": settings.ollama_strong_model if local else settings.anthropic_strong_model,
        "temperature": settings.ollama_temperature if local else None,
        "seed": settings.ollama_seed if local else None,
        "thinking": settings.ollama_think if local else None,
        "judge_prompt_version": JUDGE_PROMPT_VERSION,
    }


def run_judge_check() -> None:
    settings = Settings(ollama_temperature=0, ollama_seed=42)
    with tracing_context(enabled=False):
        result = asyncio.run(check_judge(ClaimJudge(build_llm_client(settings))))
    path = write_scorecard(
        {**paragraph_model_config(settings), "git_commit": git_revision(), **result}
    )
    print(f"Judge agreement: {result['agreement']}")
    print(f"Scorecard: {path}")


def run_paragraph_eval(evaluation: str, paragraphs: list[Paragraph]) -> None:
    settings = Settings(ollama_temperature=0, ollama_seed=42)
    llm = build_llm_client(settings)
    judge = ClaimJudge(llm)
    local = settings.llm_provider == "ollama"
    config = {
        **paragraph_model_config(settings),
        "evaluation": evaluation,
        "dataset": "scifact-paragraphs",
        "sample_size": len(paragraphs),
        "git_commit": git_revision(),
        "fast_model": settings.ollama_fast_model if local else settings.anthropic_fast_model,
        "extractor_prompt_version": ClaimExtractor.prompt_version,
        "max_claims": settings.fact_check_max_claims,
    }
    with tracing_context(enabled=False):
        if evaluation == "extraction":
            extractor = ClaimExtractor(llm, max_claims=settings.fact_check_max_claims)
            result = asyncio.run(evaluate_extraction(extractor, judge, paragraphs))
        else:
            corpus = load_corpus(DEFAULT_CORPUS_PATH)
            graph = build_fact_check_graph(
                llm,
                BM25Retriever(corpus),
                top_k=settings.fact_check_top_k,
                max_claims=settings.fact_check_max_claims,
            )
            result = asyncio.run(
                evaluate_end_to_end(
                    graph, judge, paragraphs, max_concurrency=settings.fact_check_max_concurrency
                )
            )
            config.update(
                retriever="bm25",
                top_k=settings.fact_check_top_k,
                verifier_prompt_version=Verifier.prompt_version,
            )
    path = write_scorecard({**config, **result})
    print(f"{evaluation} scorecard ({len(paragraphs)} paragraphs): {path}")


def run_grammar(cases: list[GrammarCase]) -> None:
    settings = Settings(ollama_temperature=0, ollama_seed=42)
    agent = GrammarAgent(build_llm_client(settings))
    local = settings.llm_provider == "ollama"
    git_commit = git_revision()
    with tracing_context(enabled=False):
        result = asyncio.run(evaluate_grammar(agent, cases))
    path = write_scorecard(
        {
            "evaluation": "grammar",
            "dataset": "scifact-grammar-cases",
            "sample_size": len(cases),
            "git_commit": git_commit,
            "provider": settings.llm_provider,
            "model": settings.ollama_fast_model if local else settings.anthropic_fast_model,
            "prompt_version": agent.prompt_version,
            "temperature": settings.ollama_temperature if local else None,
            "seed": settings.ollama_seed if local else None,
            **result,
        }
    )
    print(f"Grammar scorecard ({len(cases)} cases): {path}")


if __name__ == "__main__":
    main()
