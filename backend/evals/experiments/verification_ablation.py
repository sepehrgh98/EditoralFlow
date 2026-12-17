"""Compare the four Phase 4 verification variants on the same SciFact claims."""

import fcntl
import json
from dataclasses import dataclass
from hashlib import file_digest, sha256
from pathlib import Path
from uuid import uuid4

from langsmith import tracing_context

from app.agents.verifier import BaseVerifier, VerdictAnswer, Verifier
from app.core.config import Settings
from app.llm.context import call_context
from app.llm.factory import build_llm_client
from app.observability.client import observe_client
from app.retrieval.corpus import load_corpus
from app.retrieval.factory import build_context_assembler, build_retriever
from app.workflows.fact_check_graph import build_claim_graph
from evals.core.datasets import SciFactClaim, load_scifact_dev, select_dev100
from evals.core.report import RESULTS_DIR, write_scorecard
from evals.core.spend import track_spend
from evals.runners.claim_loop import evaluate_claim_loop


class VerifierV2(BaseVerifier[VerdictAnswer]):
    name = "verifier_v2"
    prompt_version = "2"
    output_schema = VerdictAnswer
    prompts_dir = Path(__file__).parents[1] / "prompts"


@dataclass(frozen=True)
class Variant:
    name: str
    title: str
    top_k: int
    self_check: bool = False
    max_retries: int = 0


VARIANTS = (
    Variant("base", "Base", top_k=3),
    Variant("context", "+ context", top_k=5),
    Variant("self-check", "+ self-check", top_k=5, self_check=True),
    Variant("retry", "+ retry", top_k=5, self_check=True, max_retries=1),
)

COLUMNS = (
    ("accuracy", "Accuracy"),
    ("flip_rate", "Flip rate"),
    ("abstention_rate", "Abstention"),
    ("needs_review_rate", "Needs review"),
    ("cost_usd_per_claim", "Cost / claim"),
    ("latency_ms_per_claim", "Time / claim"),
)


def _comparison(rows: dict[str, dict[str, object]]) -> str:
    headings = " | ".join(title for _, title in COLUMNS)
    lines = [
        "# Phase 4 verification ablation",
        "",
        "Base uses verifier prompt v2. The context row adds the sentence budget, "
        "five-paper search and prompt v3.",
        "",
        f"| Version | {headings} |",
        "| --- | " + " | ".join(["---:"] * len(COLUMNS)) + " |",
    ]
    for variant in VARIANTS:
        row = rows.get(variant.name)
        if row is None:
            lines.append(f"| {variant.title} | " + " | ".join(["pending"] * len(COLUMNS)) + " |")
            continue
        metrics = row["metrics"]
        assert isinstance(metrics, dict)
        values = []
        for key, _ in COLUMNS:
            value = metrics.get(key)
            if value is None:
                values.append("—")
            elif key == "cost_usd_per_claim":
                values.append(f"${value:.4f}")
            elif key == "latency_ms_per_claim":
                values.append(f"{value:.0f} ms")
            else:
                values.append(f"{value:.1%}")
        lines.append(f"| [{variant.title}]({variant.name}.md) | " + " | ".join(values) + " |")
    return "\n".join(lines) + "\n"


async def run_verification_ablation(
    settings: Settings,
    *,
    run_config: dict[str, object],
    limit: int | None,
    directory: Path | None,
    row: str | None,
) -> Path:
    claims = select_dev100(load_scifact_dev())[:limit]
    with settings.corpus_path.open("rb") as corpus_file:
        corpus_digest = file_digest(corpus_file, "sha256").hexdigest()
    claim_digest = sha256(
        json.dumps(
            [(claim.id, claim.text, claim.label, claim.evidence) for claim in claims],
            sort_keys=True,
        ).encode()
    ).hexdigest()
    manifest = {
        "dataset": "scifact-dev-100",
        "sample_size": len(claims),
        "claim_sha256": claim_digest,
        "corpus_sha256": corpus_digest,
        **run_config,
        "retriever": settings.retriever,
        "reranker_model": settings.reranker_model,
        "rerank_candidates": settings.rerank_candidates,
        "llm_max_tokens": settings.llm_max_tokens,
        "ollama_num_ctx": settings.ollama_num_ctx if settings.llm_provider == "ollama" else None,
        "context_token_budget": settings.context_token_budget,
        "reranker_relevance_threshold": settings.reranker_relevance_threshold,
        "confidence_threshold": None,
    }
    directory = directory or RESULTS_DIR / "verification-ablation" / uuid4().hex
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".run.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError(f"An ablation is already running in {directory}.") from exc
        manifest_path = directory / "manifest.json"
        if manifest_path.exists():
            if json.loads(manifest_path.read_text(encoding="utf-8")) != manifest:
                raise ValueError(f"Ablation settings, data or revision changed for {directory}.")
        else:
            temporary = manifest_path.with_suffix(".tmp")
            temporary.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
            temporary.replace(manifest_path)
        return await _run_rows(settings, directory, claims, manifest, row)


async def _run_rows(
    settings: Settings,
    directory: Path,
    claims: list[SciFactClaim],
    manifest: dict[str, object],
    row: str | None,
) -> Path:
    results: dict[str, dict[str, object]] = {}
    for variant in VARIANTS:
        path = directory / f"{variant.name}.json"
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            if saved.get("variant") != variant.name or any(
                saved.get(key) != value for key, value in manifest.items()
            ):
                raise ValueError(f"Ablation scorecard does not match its run: {path}.")
            results[variant.name] = saved
    pending = [
        variant
        for variant in VARIANTS
        if variant.name not in results and (row is None or row == variant.name)
    ]
    comparison = directory / "comparison.md"
    comparison.write_text(_comparison(results), encoding="utf-8")
    print(f"Ablation directory: {directory}", flush=True)
    if pending:
        corpus = load_corpus(settings.corpus_path)
        with tracing_context(enabled=False), call_context(source="eval"):
            async with (
                observe_client(build_llm_client(settings), settings) as (llm, _),
                build_retriever(settings, corpus) as retriever,
            ):
                assembler = (
                    await build_context_assembler(settings, retriever)
                    if any(variant.name != "base" for variant in pending)
                    else None
                )
                for variant in pending:
                    print(f"Running {variant.title} ({len(claims)} claims)", flush=True)
                    historical = variant.name == "base"
                    graph = build_claim_graph(
                        llm,
                        retriever,
                        top_k=variant.top_k,
                        context_assembler=None if historical else assembler,
                        max_retries=variant.max_retries,
                        reranker_relevance_threshold=settings.reranker_relevance_threshold,
                        verifier=VerifierV2(llm) if historical else None,
                        self_check_enabled=variant.self_check,
                    )
                    with track_spend("claim_loop") as spend:
                        result = await evaluate_claim_loop(graph, claims)
                    if historical:
                        # Prompt v2 did not ask for confidence.
                        result["accuracy_coverage"] = []
                        result["calibration_bins"] = []
                    scorecard = {
                        **manifest,
                        "evaluation": "claim_loop",
                        "variant": variant.name,
                        "top_k": variant.top_k,
                        "verifier_prompt_version": (
                            VerifierV2.prompt_version if historical else Verifier.prompt_version
                        ),
                        "self_check": variant.self_check,
                        "max_retries": variant.max_retries,
                        **result,
                        "spend": spend.model_dump(),
                    }
                    temporary = directory / f".{variant.name}-{uuid4().hex}.json"
                    write_scorecard(scorecard, output=temporary)
                    temporary.with_suffix(".md").replace(directory / f"{variant.name}.md")
                    temporary.replace(directory / f"{variant.name}.json")
                    results[variant.name] = scorecard
                    print(f"Estimated cost for {variant.title}: ${spend.cost_usd:.4f}")
                    comparison.write_text(_comparison(results), encoding="utf-8")
    print(f"Comparison: {comparison}")
    return comparison
