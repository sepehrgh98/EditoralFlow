"""A completed chat survives restarting the backend and stays with its review."""

import pytest

from app.storage.reviews import ReviewRepository
from tests.support.api import client_with
from tests.support.fakes import FakeLLM

pytestmark = pytest.mark.integration


async def test_assistant_history_survives_restart(database_url: str) -> None:
    reviews = ReviewRepository(database_url)
    await reviews.initialize()
    job = await reviews.create_review("A saved draft.")
    other = await reviews.create_review("Another saved draft.")
    for review in (job, other):
        assert await reviews.transition(review.id, expected="queued", status="waiting_for_editor")
    endpoint = f"/reviews/{job.id}/assistant"
    first_llm = FakeLLM(["The paper says this [101:0]."])
    with client_with(first_llm, database_url=database_url) as client:
        response = client.post(endpoint, json={"question": "What does the paper say?"})
        assert response.status_code == 200
        first = response.json()
        assert first["response"]["citations"][0]["sentence_index"] == 0

    second_llm = FakeLLM(["That was the first sentence of the abstract."])
    with client_with(second_llm, database_url=database_url) as client:
        assert client.get(endpoint).json() == [first]
        assert client.get(f"/reviews/{other.id}/assistant").json() == []
        response = client.post(endpoint, json={"question": "Where was that?"})
        assert response.status_code == 200
        second = response.json()
        assert second["id"] > first["id"]
        assert client.get(endpoint).json() == [first, second]

    [answer] = [call for call in second_llm.calls if call.method == "generate_with_tools"]
    assert [message.text for message in answer.messages] == [
        first["question"],
        first["response"]["answer"],
        second["question"],
    ]
