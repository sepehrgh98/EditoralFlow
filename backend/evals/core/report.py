"""Write and compare local evaluation scorecards."""

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from evals.runners.retrieval import RetrievalResult

RESULTS_DIR = Path(__file__).parents[1] / "results"
BASELINES = RESULTS_DIR.parent / "benchmarks" / "baselines"
BASELINE_PATH = BASELINES / "baseline.json"
RETRIEVAL_BASELINE_PATH = BASELINES / "retrieval.json"
DROP_MARGIN = 0.01
LOOP_DIAGNOSTICS = {
    "claim_loop.retry_rate",
    "claim_loop.critic_rejection_rate",
    "claim_loop.needs_review_rate",
    "claim_loop.latency_ms_per_claim",
    "claim_loop.cost_usd_per_claim",
}
VERDICT_METRICS = ("accuracy", "macro_f1", "flip_rate", "abstention_rate")


class RetrievalScorecard(RetrievalResult):
    dataset: str
    retriever: str
    git_commit: str


def _stages(scorecard: Mapping[str, object]) -> Mapping[str, object]:
    stages = scorecard.get("stages")
    if isinstance(stages, dict):
        return stages
    stage = scorecard.get("evaluation")
    if not isinstance(stage, str):
        if "normal_all" in scorecard:
            stage = "verifier"
        else:
            stage = "retrieval" if scorecard.get("retriever") == "bm25" else "judge"
    return {stage: scorecard}


def metric_values(scorecard: Mapping[str, object]) -> dict[str, float]:
    metrics: dict[str, float] = {}

    def add(prefix: str, values: object) -> None:
        if isinstance(values, dict):
            for name, value in values.items():
                if type(value) in (int, float) and math.isfinite(value):
                    metrics[f"{prefix}.{name}"] = float(value)

    for stage, data in _stages(scorecard).items():
        if not isinstance(data, dict):
            continue
        add(stage, data.get("metrics"))
        if stage == "judge":
            add(stage, {"agreement": data.get("agreement")})
        if stage == "verifier":
            paired = data.get("paired")
            if not isinstance(paired, dict):
                paired = {}
            for name, section in {
                "normal_all": data.get("normal_all"),
                "paired.normal": paired.get("normal"),
                "paired.oracle": paired.get("oracle"),
            }.items():
                if isinstance(section, dict):
                    prefix = f"{stage}.{name}"
                    add(prefix, {key: section.get(key) for key in VERDICT_METRICS})
                    add(f"{prefix}.citations", section.get("citations"))
    return metrics


def _cell(value: object) -> str:
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("|", "&#124;")
        .replace("\n", " ")
    )


def render_markdown(scorecard: Mapping[str, object]) -> str:
    lines = ["# Evaluation scorecard", ""]

    def settings(data: Mapping[str, object]) -> str:
        pairs = [
            f"**{_cell(key)}** {_cell(value)}"
            for key, value in data.items()
            if value is None or type(value) in (str, bool, int, float)
        ]
        return " · ".join(pairs)

    lines.append(settings(scorecard))
    stages = _stages(scorecard)
    if isinstance(scorecard.get("stages"), dict):
        for stage, data in stages.items():
            if isinstance(data, dict):
                lines.extend(["", f"- **{_cell(stage)}** {settings(data)}"])
    lines.extend(["", "## Metrics", "", "| Metric | Score |", "| --- | ---: |"])
    lines.extend(
        f"| {_cell(key)} | {number:.4f} |" for key, number in metric_values(scorecard).items()
    )
    claim_loop = stages.get("claim_loop")
    if isinstance(claim_loop, dict):
        curve = claim_loop.get("accuracy_coverage", [])
        bins = claim_loop.get("calibration_bins", [])

        def score(value: float | None) -> str:
            return f"{value:.4f}" if value is not None else "—"

        if curve:
            lines.extend(
                [
                    "",
                    "## Accuracy vs. coverage",
                    "",
                    "| Confidence cutoff | Answered | Coverage | Accuracy |",
                    "| ---: | ---: | ---: | ---: |",
                ]
            )
            lines.extend(
                f"| {row['threshold']} | {row['answered']} | {score(row['coverage'])} | "
                f"{score(row['accuracy'])} |"
                for row in curve
            )
        if bins:
            lines.extend(
                [
                    "",
                    "## Confidence calibration",
                    "",
                    "| Confidence range | Claims | Mean confidence | Accuracy |",
                    "| --- | ---: | ---: | ---: |",
                ]
            )
            lines.extend(
                f"| {row['lower']:.1f}–{row['upper']:.1f} | {row['claims']} | "
                f"{score(row['mean_confidence'])} | {score(row['accuracy'])} |"
                for row in bins
            )
    spends = [
        (stage, data["spend"])
        for stage, data in stages.items()
        if isinstance(data, dict) and isinstance(data.get("spend"), dict)
    ]
    if spends:
        lines.extend(
            [
                "",
                "## Estimated cost",
                "",
                "| Stage | Calls | Input tokens | Output tokens | Cost (USD) |",
                "| --- | ---: | ---: | ---: | ---: |",
            ]
        )
        for stage, spend in spends:
            lines.append(
                f"| {_cell(stage)} | {spend.get('calls', 0)} | {spend.get('input_tokens', 0)} | "
                f"{spend.get('output_tokens', 0)} | {float(spend.get('cost_usd', 0)):.4f} |"
            )
    lines.extend(["", "## Case details"])
    for stage, data in stages.items():
        if not isinstance(data, dict):
            continue
        lines.extend(["", f"### {_cell(stage)}", ""])
        errors = data.get("errors", data.get("misses", []))
        groups = errors if isinstance(errors, dict) else {"errors": errors}
        if not any(groups.values()):
            lines.append("- No errors recorded.")
        for group, rows in groups.items():
            if rows:
                lines.extend(["", f"#### {_cell(group)}", ""])
                for row in rows:
                    detail = "; ".join(f"{key} = {value}" for key, value in row.items())
                    lines.append(f"- {_cell(detail)}")
    return "\n".join(lines) + "\n"


def write_scorecard(
    scorecard: Mapping[str, object],
    results_dir: Path = RESULTS_DIR,
    *,
    output: Path | None = None,
) -> Path:
    if output is None:
        date = datetime.now(UTC).date().isoformat()
        output = results_dir / f"{date}-{uuid4().hex}" / "scorecard.json"
    if output.suffix != ".json":
        raise ValueError("Scorecard output path must end in .json")
    output.parent.mkdir(parents=True, exist_ok=True)
    path = output
    path.write_text(json.dumps(dict(scorecard), indent=2) + "\n", encoding="utf-8")
    path.with_suffix(".md").write_text(render_markdown(scorecard), encoding="utf-8")
    return path


def latest_scorecard(results_dir: Path = RESULTS_DIR) -> Path:
    paths = list(results_dir.glob("*/scorecard.json"))
    if not paths:
        raise ValueError(
            f"No scorecards under {results_dir}. Run make eval-retrieval or make eval."
        )
    return max(paths, key=lambda path: path.stat().st_mtime_ns)


@dataclass(frozen=True)
class MetricComparison:
    metric: str
    baseline: float | None
    current: float | None
    margin: float
    status: str


def compare(
    baseline: Mapping[str, object], current: Mapping[str, object], *, stage: str | None = None
) -> list[MetricComparison]:
    expected = metric_values(baseline)
    actual = metric_values(current)
    if stage is not None:
        expected = {name: value for name, value in expected.items() if name.startswith(f"{stage}.")}
        actual = {name: value for name, value in actual.items() if name.startswith(f"{stage}.")}
    if not expected:
        raise ValueError("Baseline contains no metrics for this comparison")
    rows = []
    for name in sorted(expected.keys() | actual.keys()):
        old, new = expected.get(name), actual.get(name)
        if old is None:
            status = "no baseline"
        elif name in LOOP_DIAGNOSTICS:
            status = "reported"
        elif new is None:
            status = "missing"
        else:
            lower_is_better = name.endswith((".flip_rate", ".expected_calibration_error"))
            drop = new - old if lower_is_better else old - new
            status = (
                "regression" if drop > DROP_MARGIN and not math.isclose(drop, DROP_MARGIN) else "ok"
            )
        rows.append(MetricComparison(name, old, new, DROP_MARGIN, status))
    return rows


def format_comparison(rows: list[MetricComparison]) -> str:
    def number(value: float | None) -> str:
        return f"{value:+.4f}" if value is not None else "—"

    lines = ["Metric | Baseline | Current | Change | Margin | Status"]
    for row in rows:
        delta = (
            row.current - row.baseline
            if row.current is not None and row.baseline is not None
            else None
        )
        lines.append(
            f"{row.metric} | {number(row.baseline)} | {number(row.current)} | "
            f"{number(delta)} | {number(row.margin)} | {row.status}"
        )
    return "\n".join(lines)
