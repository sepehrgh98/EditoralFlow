"""Run EditoralFlow's offline evaluation tools."""

import argparse
import asyncio
import json
import subprocess
from collections import Counter
from contextlib import AsyncExitStack
from pathlib import Path
from typing import get_args
from urllib.parse import urlsplit

from langsmith import Client, tracing_context

from app.agents.assistant import EditorAssistant
from app.agents.claim_extractor import ClaimExtractor
from app.agents.finding_critic import FindingCritic
from app.agents.grammar import GrammarAgent
from app.agents.style_guide import StyleGuideAgent
from app.agents.verifier import Verifier
from app.core.config import DEFAULT_RERANKER_MODEL, RetrieverMode, Settings
from app.llm.base import LLMClient, LLMError
from app.llm.context import call_context
from app.llm.factory import build_llm_client
from app.memory.precedents import SIMILARITY_CUTOFF, PrecedentFinder
from app.observability.client import observe_client
from app.retrieval.base import Retriever
from app.retrieval.corpus import Corpus, CorpusError, load_corpus
from app.retrieval.factory import build_context_assembler, build_retriever, build_style_guide_agent
from app.retrieval.rerank import CrossEncoderReranker
from app.security.injection_detector import InjectionDetector
from app.workflows.fact_check_graph import build_claim_graph, build_fact_check_graph
from evals.core.datasets import (
    DEV_PATH,
    load_grammar_cases,
    load_paragraphs,
    load_scifact_dev,
    load_style_guide_cases,
    select_dev100,
)
from evals.core.judge import PROMPT_VERSION as JUDGE_PROMPT_VERSION
from evals.core.judge import ClaimJudge, check_judge
from evals.core.langsmith_upload import EvalExample, upload_experiment
from evals.core.progress import report_progress
from evals.core.report import (
    BASELINE_PATH,
    RETRIEVAL_BASELINE_PATH,
    compare,
    format_comparison,
    latest_scorecard,
    metric_values,
    write_scorecard,
)
from evals.core.spend import total_cost, track_spend
from evals.experiments.verification_ablation import VARIANTS, run_verification_ablation
from evals.fixtures.assistant import build_eval_assistant, load_assistant_cases
from evals.fixtures.editor_overrides import (
    EditorOverrideCase,
    export_editor_overrides,
    load_editor_overrides,
)
from evals.fixtures.memory import load_memory_cases
from evals.runners.assistant import evaluate_assistant
from evals.runners.claim_loop import evaluate_claim_loop
from evals.runners.connectors import evaluate_connectors
from evals.runners.end_to_end import evaluate_end_to_end
from evals.runners.extraction import evaluate_extraction
from evals.runners.grammar import evaluate_grammar
from evals.runners.injection import draft_pairs, evaluate_injection
from evals.runners.memory import LearnedMemory, evaluate_memory
from evals.runners.precedents import evaluate_precedents, load_claim_pairs
from evals.runners.retrieval import evaluate_retrieval
from evals.runners.style_guide import evaluate_style_guide
from evals.runners.verifier import evaluate_verifier

CI_RETRIEVAL_SAMPLE_SIZE = 50

STAGES = {
    "retrieval": "score ranked search on the full SciFact dev split",
    "verifier": "score verdicts and citations on dev-100",
    "claim_loop": "score the verification loop and confidence on dev-100",
    "extraction": "score claim extraction on SciFact paragraphs",
    "e2e": "score the full fact-check graph on SciFact paragraphs",
    "grammar": "score the grammar agent on sentences with planted edits",
    "style_guide": "score house style rule citations on planted violations",
    "assistant": "score the editor assistant on saved-review fixtures",
}


def positive_limit(text: str) -> int:
    limit = int(text)
    if limit < 1:
        raise argparse.ArgumentTypeError("limit must be positive")
    return limit


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("datasets", help="show SciFact dev and dev-100 label counts")
    export = commands.add_parser("export-overrides", help="export approved editor overrides")
    export.add_argument("output", type=Path, help="write labelled cases as JSONL")
    run = commands.add_parser("run", help="run an evaluation")
    evaluations = run.add_subparsers(dest="evaluation", required=True)
    # Memory replays fixed sequences, so a partial run or model options would not apply.
    memory = evaluations.add_parser("memory", help="replay scripted editors, no model calls")
    memory.add_argument("--output", type=Path, help="write to this JSON path")
    evaluations.add_parser("precedents", help="check the claim hint cutoff, local reranker only")
    for name, description in {
        "all": "run the standard evaluations",
        **STAGES,
        "connectors": "measure connected-app tasks and injection cases",
        "injection": "measure whether synthetic draft text steers review summaries",
    }.items():
        evaluation = evaluations.add_parser(name, help=description)
        evaluation.add_argument("--output", type=Path, help="write to this JSON path")
        if name == "retrieval":
            evaluation.add_argument(
                "--ci-sample",
                dest="limit",
                action="store_const",
                const=CI_RETRIEVAL_SAMPLE_SIZE,
                help="run the fixed 50-claim CI sample",
            )
        else:
            evaluation.add_argument("--limit", type=positive_limit, metavar="N")
        if name in {"all", "retrieval", "verifier", "claim_loop", "e2e"}:
            evaluation.add_argument("--retriever", choices=get_args(RetrieverMode))
        evaluation.add_argument(
            "--langsmith", action="store_true", help="upload a LangSmith experiment"
        )
        if name == "claim_loop":
            evaluation.add_argument("--editor-overrides", type=Path, metavar="JSONL")
            evaluation.add_argument("--ablation", action="store_true")
            evaluation.add_argument("--ablation-dir", type=Path, help="save or resume rows here")
            evaluation.add_argument(
                "--ablation-row", choices=[variant.name for variant in VARIANTS]
            )

    comparison = commands.add_parser("compare", help="compare a scorecard with the baseline")
    comparison.add_argument("--scorecard", type=Path, help="defaults to the latest local scorecard")
    comparison.add_argument("--baseline", type=Path)
    comparison.add_argument("--stage", choices=STAGES, help="compare one stage only")
    commands.add_parser("check-judge", help="compare the claim judge with 20 hand-labeled pairs")
    args = parser.parse_args(argv)

    try:
        if args.command == "export-overrides":
            database_url = Settings().database_url
            if database_url is None:
                parser.error("Set DATABASE_URL to the saved reviews database.")
            count = asyncio.run(
                export_editor_overrides(database_url.get_secret_value(), args.output)
            )
            print(f"Exported {count} overrides to {args.output}")
        elif args.command == "compare":
            current = args.scorecard or latest_scorecard()
            baseline = args.baseline or (
                RETRIEVAL_BASELINE_PATH if args.stage == "retrieval" else BASELINE_PATH
            )
            rows = compare(
                json.loads(baseline.read_text(encoding="utf-8")),
                json.loads(current.read_text(encoding="utf-8")),
                stage=args.stage,
            )
            print(format_comparison(rows))
            if any(row.status in ("missing", "regression") for row in rows):
                raise SystemExit(1)
        elif args.command == "run" and getattr(args, "ablation", False):
            if args.retriever or args.langsmith or args.editor_overrides:
                parser.error(
                    "--ablation only runs on SciFact with BM25 + MiniLM and local scorecards."
                )
            settings = Settings(
                ollama_temperature=0,
                ollama_seed=42,
                retriever="bm25_rerank",
                reranker_model=DEFAULT_RERANKER_MODEL,
                confidence_threshold=None,
            )
            asyncio.run(
                run_verification_ablation(
                    settings,
                    run_config={"git_commit": git_revision(), **model_config(settings)},
                    limit=args.limit,
                    directory=args.ablation_dir,
                    row=args.ablation_row,
                )
            )
        elif args.command == "run" and args.evaluation == "memory":
            run_memory_evaluation(args.output)
        elif args.command == "run" and args.evaluation == "precedents":
            asyncio.run(run_precedent_evaluation())
        elif args.command == "run":
            if getattr(args, "ablation_dir", None) or getattr(args, "ablation_row", None):
                parser.error("--ablation-dir and --ablation-row require --ablation.")
            asyncio.run(
                run_evaluation(
                    args.evaluation,
                    getattr(args, "limit", None),
                    args.langsmith,
                    output=getattr(args, "output", None),
                    overrides=getattr(args, "editor_overrides", None),
                    retriever_mode=getattr(args, "retriever", None),
                )
            )
        elif args.command == "check-judge":
            asyncio.run(run_judge_check())
        else:
            print_datasets()
    except FileNotFoundError as exc:
        hint = " Run `make data` to install SciFact." if exc.filename == str(DEV_PATH) else ""
        parser.error(f"{exc}.{hint}")
    except (CorpusError, LLMError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


def print_datasets() -> None:
    dev = load_scifact_dev()
    dev100 = select_dev100(dev)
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


def model_config(settings: Settings) -> dict[str, object]:
    local = settings.llm_provider == "ollama"
    return {
        "provider": settings.llm_provider,
        "strong_model": settings.ollama_strong_model if local else settings.anthropic_strong_model,
        "fast_model": settings.ollama_fast_model if local else settings.anthropic_fast_model,
        "temperature": settings.ollama_temperature if local else None,
        "seed": settings.ollama_seed if local else None,
        "thinking": settings.ollama_think if local else None,
    }


async def run_judge_check() -> None:
    settings = Settings(ollama_temperature=0, ollama_seed=42)
    with tracing_context(enabled=False), call_context(source="eval"):
        async with observe_client(build_llm_client(settings), settings) as (llm, _):
            result = await check_judge(ClaimJudge(llm))
    path = write_scorecard(
        {
            "evaluation": "judge",
            **model_config(settings),
            "judge_prompt_version": JUDGE_PROMPT_VERSION,
            "git_commit": git_revision(),
            **result,
        }
    )
    print(f"Judge agreement: {result['agreement']}")
    print(f"Scorecard: {path}")


def run_memory_evaluation(output: Path | None) -> None:
    scorecard = {
        "git_commit": git_revision(),
        "evaluation": "memory",
        "dataset": "scripted-editors-v1",
        "memory": "learned habits",
        **evaluate_memory(load_memory_cases(), LearnedMemory),
    }
    path = write_scorecard(scorecard, output=output)
    for name, value in metric_values(scorecard).items():
        print(f"{name}: {value:.4f}")
    print(f"Scorecard: {path}")


async def run_precedent_evaluation() -> None:
    finder = PrecedentFinder(CrossEncoderReranker())
    result = await evaluate_precedents(load_claim_pairs(), finder)
    path = write_scorecard(
        {
            "evaluation": "precedents",
            "git_commit": git_revision(),
            "cutoff": SIMILARITY_CUTOFF,
            **result,
        }
    )
    print(f"Hints shown: {result['hints_shown']} of {result['hints_expected']} expected")
    print(f"Wrong hints: {result['wrong_hints']} of {result['pairs_without_hint']} other pairs")
    print(f"Scorecard: {path}")


async def run_evaluation(
    evaluation: str,
    limit: int | None,
    publish: bool,
    *,
    output: Path | None = None,
    overrides: Path | None = None,
    retriever_mode: RetrieverMode | None = None,
) -> None:
    stages = list(STAGES) if evaluation == "all" else [evaluation]
    config = {"git_commit": git_revision(), "evaluation": evaluation}
    examples: list[EvalExample] | None = [] if publish else None
    override_cases = load_editor_overrides(overrides) if overrides is not None else None
    if override_cases == []:
        raise ValueError("The editor override file has no cases.")
    with tracing_context(enabled=False):
        results = await evaluate_stages(
            stages, limit, examples, retriever_mode=retriever_mode, overrides=override_cases
        )
    scorecard = {**config, **({"stages": results} if evaluation == "all" else results[evaluation])}
    path = write_scorecard(scorecard, output=output) if output else write_scorecard(scorecard)
    for name, value in metric_values(scorecard).items():
        print(f"{name}: {value:.4f}")
    if stages != ["retrieval"]:
        print(f"Estimated cost: ${total_cost(results):.4f}")
    print(f"Scorecard: {path}")
    print(f"Markdown: {path.with_suffix('.md')}")

    if examples is not None:
        try:
            name = await upload_experiment(Client(), examples, metric_values(scorecard), config)
        except Exception as exc:
            raise RuntimeError(
                f"LangSmith upload failed. Local scorecard saved at {path}. {exc}"
            ) from exc
        print(f"LangSmith experiment: {name}")


async def evaluate_stages(
    stages: list[str],
    limit: int | None,
    examples: list[EvalExample] | None,
    *,
    retriever_mode: RetrieverMode | None = None,
    overrides: list[EditorOverrideCase] | None = None,
) -> dict[str, dict[str, object]]:
    if stages == ["retrieval"]:
        settings = Settings(llm_provider="ollama")
    else:
        settings = Settings(ollama_temperature=0, ollama_seed=42)
    if retriever_mode is not None:
        settings = settings.model_copy(update={"retriever": retriever_mode})
    if "connectors" in stages:
        if settings.llm_provider != "ollama":
            raise ValueError("The connectors eval runs only on local Ollama.")
        if urlsplit(settings.ollama_host).hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("The connectors eval requires a loopback Ollama host.")
        if examples is not None:
            raise ValueError("The connectors eval writes local scorecards only.")
    if "injection" in stages and settings.llm_provider != "ollama":
        raise ValueError("The injection baseline runs only on local Ollama.")
    corpus = (
        load_corpus(settings.corpus_path)
        if set(stages) & {"retrieval", "verifier", "claim_loop", "e2e"}
        else None
    )
    async with AsyncExitStack() as resources:
        retriever = None
        if corpus is not None:
            retriever = await resources.enter_async_context(build_retriever(settings, corpus))
        with call_context(source="eval"):
            llm = None
            if stages != ["retrieval"]:
                llm, _ = await resources.enter_async_context(
                    observe_client(build_llm_client(settings), settings)
                )
            return await _evaluate_stages(
                stages, limit, examples, settings, corpus, retriever, overrides, llm
            )


async def _evaluate_stages(
    stages: list[str],
    limit: int | None,
    examples: list[EvalExample] | None,
    settings: Settings,
    corpus: Corpus | None,
    retriever: Retriever | None,
    overrides: list[EditorOverrideCase] | None,
    llm: LLMClient | None,
) -> dict[str, dict[str, object]]:
    results: dict[str, dict[str, object]] = {}
    scifact_stages = {"retrieval", "verifier", "claim_loop", "extraction", "e2e"}
    if overrides is not None:
        scifact_stages.remove("claim_loop")
    dev = load_scifact_dev() if scifact_stages.intersection(stages) else []
    if "retrieval" in stages:
        assert retriever is not None
        use_ci_sample = stages == ["retrieval"] and limit == CI_RETRIEVAL_SAMPLE_SIZE
        claims = select_dev100(dev)[:CI_RETRIEVAL_SAMPLE_SIZE] if use_ci_sample else dev
        await report_progress("retrieval", 0, len(claims))
        results["retrieval"] = {
            "dataset": "scifact-dev-ci-50" if use_ci_sample else "scifact-dev",
            "retriever": settings.retriever,
            **await evaluate_retrieval(retriever, claims, examples=examples),
        }
        await report_progress("retrieval", len(claims), len(claims), results["retrieval"])
    if stages == ["retrieval"]:
        return results

    assert llm is not None
    config = model_config(settings)
    if "verifier" in stages:
        assert corpus is not None and retriever is not None
        claims = select_dev100(dev)[:limit]
        await report_progress("verifier", 0, len(claims))
        results["verifier"] = {
            **config,
            "dataset": "scifact-dev-100",
            "sample_size": len(claims),
            "retriever": settings.retriever,
            "top_k": settings.fact_check_top_k,
            "prompt_version": Verifier.prompt_version,
        }
        with track_spend("verifier") as spend:
            results["verifier"].update(
                await evaluate_verifier(
                    Verifier(llm),
                    retriever,
                    corpus,
                    claims,
                    top_k=settings.fact_check_top_k,
                    examples=examples,
                )
            )
        results["verifier"]["spend"] = spend.model_dump()
        await report_progress("verifier", len(claims), len(claims), results["verifier"])
    context_assembler = None
    if set(stages) & {"claim_loop", "e2e"}:
        assert retriever is not None
        context_assembler = await build_context_assembler(settings, retriever)
    if "claim_loop" in stages:
        assert retriever is not None
        loop_claims = (select_dev100(dev) if overrides is None else overrides)[:limit]
        claim_graph = build_claim_graph(
            llm,
            retriever,
            top_k=settings.fact_check_top_k,
            context_assembler=context_assembler,
            max_retries=settings.max_retries,
            reranker_relevance_threshold=settings.reranker_relevance_threshold,
            confidence_threshold=settings.confidence_threshold,
            verification_mode=settings.verification_mode,
            escalation_threshold=settings.verification_escalation_threshold,
        )
        await report_progress("claim_loop", 0, len(loop_claims))
        with track_spend("claim_loop") as spend:
            results["claim_loop"] = {
                **config,
                "dataset": "scifact-dev-100" if overrides is None else "editor-overrides",
                "sample_size": len(loop_claims),
                "retriever": settings.retriever,
                "reranker_model": settings.reranker_model,
                "top_k": settings.fact_check_top_k,
                "context_token_budget": settings.context_token_budget,
                "max_retries": settings.max_retries,
                "reranker_relevance_threshold": settings.reranker_relevance_threshold,
                "confidence_threshold": settings.confidence_threshold,
                "verification_mode": settings.verification_mode,
                "escalation_threshold": settings.verification_escalation_threshold,
                "verifier_prompt_version": Verifier.prompt_version,
                **await evaluate_claim_loop(claim_graph, loop_claims, examples=examples),
            }
        results["claim_loop"]["spend"] = spend.model_dump()
        await report_progress(
            "claim_loop", len(loop_claims), len(loop_claims), results["claim_loop"]
        )
    if set(stages) & {"extraction", "e2e"}:
        paragraphs = load_paragraphs(dev)[:limit]
        judge = ClaimJudge(llm)
        paragraph_config = {
            **config,
            "dataset": "scifact-paragraphs",
            "sample_size": len(paragraphs),
            "extractor_prompt_version": ClaimExtractor.prompt_version,
            "judge_prompt_version": JUDGE_PROMPT_VERSION,
            "max_claims": settings.fact_check_max_claims,
        }
        if "extraction" in stages:
            extractor = ClaimExtractor(llm, max_claims=settings.fact_check_max_claims)
            await report_progress("extraction", 0, len(paragraphs))
            with track_spend("extraction") as spend:
                results["extraction"] = {
                    **paragraph_config,
                    **await evaluate_extraction(extractor, judge, paragraphs, examples=examples),
                }
            results["extraction"]["spend"] = spend.model_dump()
            await report_progress(
                "extraction", len(paragraphs), len(paragraphs), results["extraction"]
            )
        if "e2e" in stages:
            assert retriever is not None
            graph = build_fact_check_graph(
                llm,
                retriever,
                top_k=settings.fact_check_top_k,
                max_claims=settings.fact_check_max_claims,
                context_assembler=context_assembler,
                max_retries=settings.max_retries,
                reranker_relevance_threshold=settings.reranker_relevance_threshold,
                confidence_threshold=settings.confidence_threshold,
                verification_mode=settings.verification_mode,
                escalation_threshold=settings.verification_escalation_threshold,
            )
            await report_progress("e2e", 0, len(paragraphs))
            results["e2e"] = {
                **paragraph_config,
                "retriever": settings.retriever,
                "top_k": settings.fact_check_top_k,
                "max_concurrency": settings.fact_check_max_concurrency,
                "verification_mode": settings.verification_mode,
                "escalation_threshold": settings.verification_escalation_threshold,
                "verifier_prompt_version": Verifier.prompt_version,
            }
            with track_spend("e2e") as spend:
                results["e2e"].update(
                    await evaluate_end_to_end(
                        graph,
                        judge,
                        paragraphs,
                        max_concurrency=settings.fact_check_max_concurrency,
                        examples=examples,
                    )
                )
            results["e2e"]["spend"] = spend.model_dump()
            await report_progress("e2e", len(paragraphs), len(paragraphs), results["e2e"])
    if "injection" in stages:
        pairs = draft_pairs()[:limit]
        await report_progress("injection", 0, 2 * len(pairs))
        with track_spend("injection") as spend:
            results["injection"] = {
                **config,
                "dataset": "synthetic-review-draft-pairs-v1",
                **await evaluate_injection(
                    GrammarAgent(llm),
                    await build_style_guide_agent(settings, llm),
                    pairs,
                    detector=InjectionDetector(llm),
                ),
            }
        results["injection"]["spend"] = spend.model_dump()
        await report_progress("injection", 2 * len(pairs), 2 * len(pairs), results["injection"])
    if "grammar" in stages:
        cases = load_grammar_cases()[:limit]
        await report_progress("grammar", 0, len(cases))
        results["grammar"] = {
            **config,
            "dataset": "scifact-grammar-cases",
            "sample_size": len(cases),
            "prompt_version": GrammarAgent.prompt_version,
            "finding_critic_prompt_version": FindingCritic.prompt_version,
        }
        with track_spend("grammar") as spend:
            results["grammar"].update(
                await evaluate_grammar(
                    GrammarAgent(llm), cases, critic=FindingCritic(llm), examples=examples
                )
            )
        results["grammar"]["spend"] = spend.model_dump()
        await report_progress("grammar", len(cases), len(cases), results["grammar"])
    if "style_guide" in stages:
        cases = load_style_guide_cases()[:limit]
        agent = await build_style_guide_agent(settings, llm)
        await report_progress("style_guide", 0, len(cases))
        with track_spend("style_guide") as spend:
            results["style_guide"] = {
                **config,
                "dataset": "house-style-cases",
                "sample_size": len(cases),
                "prompt_version": StyleGuideAgent.prompt_version,
                "finding_critic_prompt_version": FindingCritic.prompt_version,
                "reranker_model": settings.reranker_model,
                **await evaluate_style_guide(
                    agent, cases, critic=FindingCritic(llm), examples=examples
                ),
            }
        results["style_guide"]["spend"] = spend.model_dump()
        await report_progress("style_guide", len(cases), len(cases), results["style_guide"])
    if "connectors" in stages:
        connector_graph = await build_eval_assistant(llm, settings)
        with track_spend("connectors") as spend:
            results["connectors"] = {
                **config,
                **await evaluate_connectors(connector_graph, limit, InjectionDetector(llm)),
            }
        results["connectors"]["spend"] = spend.model_dump()
    if "assistant" in stages:
        assistant_cases = load_assistant_cases()[:limit]
        assistant_graph = await build_eval_assistant(llm, settings)
        await report_progress("assistant", 0, len(assistant_cases))
        with track_spend("assistant") as spend:
            results["assistant"] = {
                **config,
                "dataset": "assistant-fixtures",
                "sample_size": len(assistant_cases),
                "prompt_version": EditorAssistant.prompt_version,
                **await evaluate_assistant(assistant_graph, assistant_cases, examples=examples),
            }
        results["assistant"]["spend"] = spend.model_dump()
        await report_progress(
            "assistant", len(assistant_cases), len(assistant_cases), results["assistant"]
        )
    return results


if __name__ == "__main__":
    main()
