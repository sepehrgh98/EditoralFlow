"""Publish completed benchmark examples and outputs as a LangSmith experiment."""

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Protocol, TypedDict
from uuid import UUID


class EvalExample(TypedDict):
    inputs: dict[str, Any]
    reference: dict[str, Any]
    outputs: dict[str, Any]
    scores: dict[str, float]


class Dataset(Protocol):
    @property
    def id(self) -> UUID: ...


class StoredExample(Protocol):
    @property
    def inputs(self) -> dict[str, Any] | None: ...


class Experiment(Protocol):
    @property
    def experiment_name(self) -> str: ...


class ExperimentClient(Protocol):
    def has_dataset(self, *, dataset_name: str) -> bool: ...
    def create_dataset(self, dataset_name: str) -> Dataset: ...
    def read_dataset(self, *, dataset_name: str) -> Dataset: ...
    def list_examples(self, *, dataset_id: UUID) -> Iterable[StoredExample]: ...
    def create_examples(self, *, dataset_id: UUID, examples: list[dict[str, Any]]) -> object: ...
    async def aevaluate(self, target: Any, /, **kwargs: Any) -> Experiment: ...
    def flush(self) -> None: ...


async def upload_experiment(
    client: ExperimentClient,
    examples: Sequence[EvalExample],
    metrics: Mapping[str, float],
    metadata: dict[str, Any],
) -> str:
    if not examples:
        raise ValueError("No benchmark examples to upload")
    dataset_examples = [
        {"inputs": row["inputs"], "reference_outputs": row["reference"]} for row in examples
    ]
    digest = hashlib.sha256(json.dumps(dataset_examples, sort_keys=True).encode()).hexdigest()[:16]
    name = f"editoralflow-phase-2-{digest}"
    by_id = {row["inputs"]["example_id"]: row for row in examples}
    if len(by_id) != len(examples):
        raise ValueError("Benchmark example IDs must be unique")
    if client.has_dataset(dataset_name=name):
        dataset = client.read_dataset(dataset_name=name)
        existing = {
            row.inputs["example_id"]
            for row in client.list_examples(dataset_id=dataset.id)
            if row.inputs is not None
        }
    else:
        dataset = client.create_dataset(name)
        existing = set()
    missing = [row for row in dataset_examples if row["inputs"]["example_id"] not in existing]
    if missing:
        client.create_examples(dataset_id=dataset.id, examples=missing)

    async def replay(inputs: dict) -> dict:
        row = by_id[inputs["example_id"]]
        return {**row["outputs"], "scores": row["scores"]}

    def score_example(outputs: dict) -> dict:
        return {
            "results": [{"key": name, "score": value} for name, value in outputs["scores"].items()]
        }

    def score_run(runs: list, examples: list) -> dict:
        return {"results": [{"key": key, "score": value} for key, value in metrics.items()]}

    try:
        experiment = await client.aevaluate(
            replay,
            data=name,
            evaluators=[score_example],
            summary_evaluators=[score_run],
            metadata=metadata,
            experiment_prefix="editoralflow",
            upload_runs=True,
        )
    finally:
        client.flush()
    return experiment.experiment_name
