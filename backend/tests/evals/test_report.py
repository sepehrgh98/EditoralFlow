import json
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from evals import __main__ as cli
from evals.core.langsmith_upload import EvalExample, upload_experiment
from evals.core.report import compare, latest_scorecard, write_scorecard

BASELINE: dict[str, object] = {
    "retriever": "bm25",
    "dataset": "scifact-dev",
    "metrics": {"recall@3": 0.85, "mrr": 0.80},
}


def test_markdown_and_latest_scorecard(tmp_path: Path) -> None:
    path = write_scorecard(
        {
            "git_commit": "abc",
            "stages": {
                "grammar": {
                    "dataset": "scifact-grammar-cases",
                    "metrics": {"recall": 0.5},
                    "errors": [{"case_id": "one|two", "text": "<script>"}],
                }
            },
        },
        tmp_path,
    )
    markdown = path.with_suffix(".md").read_text(encoding="utf-8")
    assert latest_scorecard(tmp_path) == path
    assert markdown.index("scifact-grammar-cases") < markdown.index("## Metrics")
    assert "| grammar.recall | 0.5000 |" in markdown
    assert "one&#124;two" in markdown
    assert "&lt;script&gt;" in markdown


def test_compare_legacy_baseline_and_margin() -> None:
    current = {
        "stages": {
            "retrieval": {"metrics": {"recall@3": 0.84, "mrr": 0.7899}},
            "grammar": {"metrics": {"recall": 0.5}},
        }
    }
    rows = {row.metric: row.status for row in compare(BASELINE, current)}
    assert rows == {
        "retrieval.recall@3": "ok",
        "retrieval.mrr": "regression",
        "grammar.recall": "no baseline",
    }


def test_compare_missing_and_stage_filter() -> None:
    current = {"evaluation": "grammar", "metrics": {"precision": 0.5}}
    rows = compare(BASELINE, current, stage="retrieval")
    assert {row.status for row in rows} == {"missing"}


def test_compare_cli_returns_failure_for_regression(tmp_path: Path) -> None:
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps(BASELINE), encoding="utf-8")
    scorecard = tmp_path / "scores.json"
    scorecard.write_text(
        json.dumps({"retriever": "bm25", "metrics": {"recall@3": 0.50, "mrr": 0.80}}),
        encoding="utf-8",
    )
    with pytest.raises(SystemExit) as raised:
        cli.main(["compare", "--baseline", str(baseline), "--scorecard", str(scorecard)])
    assert raised.value.code == 1


@dataclass
class FakeDataset:
    id: UUID


@dataclass
class FakeExample:
    inputs: dict


@dataclass
class FakeExperiment:
    experiment_name: str


class FakeExperiments:
    def __init__(self) -> None:
        self.dataset = FakeDataset(uuid4())
        self.name: str | None = None
        self.examples: list[dict] = []
        self.flushed = 0

    def has_dataset(self, *, dataset_name: str) -> bool:
        return self.name == dataset_name

    def create_dataset(self, dataset_name: str):
        assert self.name is None
        self.name = dataset_name
        return self.dataset

    def read_dataset(self, *, dataset_name: str):
        assert self.name == dataset_name
        return self.dataset

    def list_examples(self, *, dataset_id):
        assert dataset_id == self.dataset.id
        return [FakeExample(row["inputs"]) for row in self.examples]

    def create_examples(self, *, dataset_id, examples: list[dict]) -> None:
        assert dataset_id == self.dataset.id
        self.examples.extend(examples)

    async def aevaluate(self, target, /, **kwargs):
        assert kwargs["data"] == self.name
        assert kwargs["upload_runs"] is True
        assert kwargs["metadata"] == {"git_commit": "abc"}
        outputs = await target(self.examples[0]["inputs"])
        assert outputs["verdict"] == "supported"
        scores = [{"key": "accuracy", "score": 1}]
        assert kwargs["evaluators"][0](outputs) == {"results": scores}
        assert kwargs["summary_evaluators"][0]([], []) == {"results": scores}
        return FakeExperiment("editoralflow-test")

    def flush(self) -> None:
        self.flushed += 1


async def test_upload_replays_outputs_and_reuses_dataset() -> None:
    client = FakeExperiments()
    example: EvalExample = {
        "inputs": {"example_id": "verifier:1", "claim": "example"},
        "reference": {"verdict": "supported"},
        "outputs": {"verdict": "supported"},
        "scores": {"accuracy": 1},
    }
    for _ in range(2):
        result = await upload_experiment(client, [example], {"accuracy": 1}, {"git_commit": "abc"})
        assert result == "editoralflow-test"
    assert client.examples == [
        {"inputs": example["inputs"], "reference_outputs": example["reference"]}
    ]
    assert client.flushed == 2


async def test_upload_failure_leaves_local_scorecards(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    async def fake_stages(*args, **kwargs):
        return {"retrieval": BASELINE}

    async def failed_upload(*args):
        path = latest_scorecard(tmp_path)
        assert path.with_suffix(".md").is_file()
        raise ValueError("mock upload error")

    monkeypatch.setattr(cli, "git_revision", lambda: "abc")
    monkeypatch.setattr(cli, "evaluate_stages", fake_stages)
    monkeypatch.setattr(cli, "write_scorecard", lambda card: write_scorecard(card, tmp_path))
    monkeypatch.setattr(cli, "Client", object)
    monkeypatch.setattr(cli, "upload_experiment", failed_upload)
    with pytest.raises(RuntimeError, match="Local scorecard saved"):
        await cli.run_evaluation("retrieval", None, True)
    assert latest_scorecard(tmp_path).is_file()
