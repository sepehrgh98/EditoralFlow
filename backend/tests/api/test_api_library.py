"""Library endpoints reuse the shared read tools (Phase 6.5, ADR 0035)."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.agents.style_guide import load_style_guide
from tests.support.api import by_agent, client_with
from tests.support.fakes import FakeLLM


@pytest.fixture
def client() -> Iterator[TestClient]:
    with client_with(FakeLLM(responder=by_agent)) as test_client:
        yield test_client


def test_search_and_open_a_paper(client: TestClient) -> None:
    search = client.get("/library/sources", params={"q": "statin mortality", "k": 1})
    assert search.status_code == 200
    [match] = search.json()["matches"]
    assert match["doc_id"] == "101"

    paper = client.get(f"/library/papers/{match['doc_id']}")
    assert paper.status_code == 200
    body = paper.json()
    assert body["title"] == match["title"]
    assert [item["sentence_index"] for item in body["sentences"]] == list(
        range(len(body["sentences"]))
    )

    assert client.get("/library/papers/no-such-paper").status_code == 404
    assert client.get("/library/sources", params={"q": ""}).status_code == 422
    assert client.get("/library/sources", params={"q": "x", "k": 50}).status_code == 422


def test_style_rules_list_all_or_match_a_query(client: TestClient) -> None:
    guide = load_style_guide()
    everything = client.get("/library/style-rules").json()["rules"]
    assert [rule["rule_id"] for rule in everything] == [rule.doc_id for rule in guide]

    first = everything[0]
    by_id = client.get("/library/style-rules", params={"q": first["rule_id"].lower()}).json()
    assert by_id["rules"] == [first]
