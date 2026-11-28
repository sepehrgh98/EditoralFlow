"""Write machine-readable evaluation scorecards."""

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from evals.runners.retrieval import RetrievalResult

RESULTS_DIR = Path(__file__).with_name("results")


class RetrievalScorecard(RetrievalResult):
    dataset: str
    retriever: str
    git_commit: str


def write_scorecard(scorecard: RetrievalScorecard, results_dir: Path = RESULTS_DIR) -> Path:
    date = datetime.now(UTC).date().isoformat()
    run_dir = results_dir / f"{date}-{uuid4().hex}"
    run_dir.mkdir(parents=True)
    path = run_dir / "scorecard.json"
    path.write_text(json.dumps(scorecard, indent=2) + "\n", encoding="utf-8")
    return path
