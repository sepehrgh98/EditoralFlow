from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg import AsyncConnection
from psycopg.errors import ObjectNotInPrerequisiteState
from pydantic import SecretStr

from app.main import create_app
from app.models.editor_decision import ApproveDecision, ClaimOverride
from app.storage.reviews import ReviewRepository
from tests.support.api import make_settings
from tests.support.fakes import FakeLLM

pytestmark = pytest.mark.integration


async def test_audit_records_decisions_and_preserves_immutable_history(database_url: str) -> None:
    repository = ReviewRepository(database_url)
    await repository.initialize()
    await repository.initialize()
    job = await repository.create_review("Private draft text.")
    await repository.transition(job.id, expected="queued", status="waiting_for_editor")
    decision = ApproveDecision(
        action="approve",
        editor_name="Private editor name",
        overrides=[
            ClaimOverride(claim_id="c1", label="supported", reason="Private override reason.")
        ],
    )
    saved = await repository.record_decision(job.id, 1, decision)
    assert saved is not None
    assert await repository.record_decision(job.id, 1, decision) is None
    events = await repository.audit.list_events(
        action=None, review_id=job.id, limit=10, before=None
    )
    assert [event.action for event in events] == ["override_saved", "approve", "review_created"]
    assert events[0].details == {"claim_id": "c1", "label": "supported"}
    assert events[1].details == {"decision_id": saved.id}
    assert all(event.version == 1 and event.ip_hash is None for event in events)

    for statement in (
        "UPDATE audit_events SET actor = 'someone else'",
        "DELETE FROM audit_events",
        "TRUNCATE audit_events",
    ):
        with pytest.raises(ObjectNotInPrerequisiteState, match="append-only"):
            async with await AsyncConnection.connect(database_url) as conn:
                await conn.execute(statement)


async def test_audit_warning_is_written_once_per_draft(database_url: str) -> None:
    repository = ReviewRepository(database_url)
    await repository.initialize()
    review_id = uuid4()
    for _ in range(2):
        await repository.audit.record(
            "injection_detected", review_id=review_id, version=1, details={"count": 1}
        )
    rows = await repository.audit.list_events(
        action="injection_detected", review_id=review_id, limit=10, before=None
    )
    assert len(rows) == 1


@pytest.mark.parametrize(
    ("enabled", "host", "expected"),
    [
        (False, "127.0.0.1", 403),
        (True, "192.0.2.1", 403),
        (True, "127.0.0.1", 200),
    ],
)
def test_audit_local_read_access(
    database_url: str, enabled: bool, host: str, expected: int
) -> None:
    settings = make_settings().model_copy(
        update={"database_url": SecretStr(database_url), "audit_local_enabled": enabled}
    )
    with TestClient(create_app(settings, FakeLLM()), client=(host, 8000)) as client:
        created = client.post("/reviews", json={"article": "Private draft text."})
        assert created.status_code == 202
        review_id = created.json()["id"]
        response = client.get("/audit", params={"action": "review_created", "review_id": review_id})
        assert response.status_code == expected
        if enabled and expected == 200:
            [event] = response.json()
            assert event["review_id"] == review_id
            assert event["details"] == {}
