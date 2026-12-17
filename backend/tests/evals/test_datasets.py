import json
from pathlib import Path

import pytest

from evals import __main__ as cli
from evals.core.datasets import SciFactClaim, load_scifact_dev, select_dev100


def test_load_scifact_dev(tmp_path: Path) -> None:
    path = tmp_path / "claims_dev.jsonl"
    rows = [
        {
            "id": 1,
            "claim": "First.",
            "evidence": {
                "17": [
                    {"label": "SUPPORT", "sentences": [0, 2]},
                    {"label": "SUPPORT", "sentences": [3]},
                ],
                "18": [{"label": "SUPPORT", "sentences": [1]}],
            },
        },
        {
            "id": 2,
            "claim": "Second.",
            "evidence": {"19": [{"label": "CONTRADICT", "sentences": [0]}]},
        },
        {"id": 3, "claim": "Third.", "evidence": {}, "cited_doc_ids": [20]},
    ]
    path.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
    assert load_scifact_dev(path) == [
        SciFactClaim(1, "First.", "supported", {"17": ((0, 2), (3,)), "18": ((1,),)}),
        SciFactClaim(2, "Second.", "contradicted", {"19": ((0,),)}),
        SciFactClaim(3, "Third.", "not_enough_info", {}),
    ]


def test_invalid_row_reports_location(tmp_path: Path) -> None:
    path = tmp_path / "claims_dev.jsonl"
    path.write_text('{"id": 1, "claim": "First.", "evidence": {}}\n{}', encoding="utf-8")
    with pytest.raises(ValueError, match=r"claims_dev.jsonl:2: invalid SciFact claim"):
        load_scifact_dev(path)


def test_dev100_uses_committed_ids() -> None:
    claims = [SciFactClaim(i, "Claim.", "supported", {}) for i in range(2000)]
    sample = select_dev100(claims)
    assert len({claim.id for claim in sample}) == 100
    assert select_dev100(list(reversed(claims))) == sample

    with pytest.raises(ValueError, match="claim IDs missing"):
        select_dev100([])


def test_cli_prints_both_label_distributions(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    claims = [SciFactClaim(i, "Claim.", "contradicted", {}) for i in range(2000)]
    monkeypatch.setattr(cli, "load_scifact_dev", lambda: claims)
    cli.main(["datasets"])
    assert [row.split() for row in capsys.readouterr().out.splitlines()] == [
        ["Dataset", "Total", "supported", "contradicted", "not_enough_info"],
        ["dev", "2000", "0", "2000", "0"],
        ["dev-100", "100", "0", "100", "0"],
    ]
