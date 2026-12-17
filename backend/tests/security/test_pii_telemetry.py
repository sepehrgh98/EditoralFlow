import json
import logging
from typing import Any
from uuid import uuid4

import pytest
from langsmith import Client, trace, tracing_context
from pydantic import BaseModel

from app.core.logging import MaskingFormatter
from app.core.tracing import MaskedTracingClient
from app.security.pii import mask_value

PLANTED = (
    "alex@example.test",
    "+1 (212) 555-0142",
    "https://example.test/private",
    "4111-1111-1111-1111",
    "078-05-1120",
)
DRAFT = "Contact " + ", ".join(PLANTED)
PLACEHOLDERS = ("[EMAIL]", "[PHONE]", "[URL]", "[CARD]", "[ID]")


def assert_masked(text: str) -> None:
    assert all(item not in text for item in PLANTED)
    assert all(item in text for item in PLACEHOLDERS)


def test_structured_masking_preserves_original_and_metrics() -> None:
    class Draft(BaseModel):
        article: str

    value = {"draft": Draft(article=DRAFT), "metrics": [42, 1.5]}
    masked = mask_value(value)
    assert_masked(masked["draft"]["article"])
    assert masked["metrics"] == [42, 1.5]
    assert value["draft"].article == DRAFT


def test_formatter_masks_interpolated_messages_and_exceptions(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.handler.setFormatter(MaskingFormatter(logging.Formatter("%(message)s")))
    logger = logging.getLogger(__name__)
    try:
        raise ValueError(DRAFT)
    except ValueError:
        logger.exception("Failed to process %s", DRAFT)
    assert_masked(caplog.text)
    assert "ValueError" in caplog.text


def test_trace_masks_nested_run_inputs_outputs_metadata_and_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    creates: list[dict[str, Any]] = []
    updates: list[dict[str, Any]] = []

    def create(_self: Client, name: str, inputs: dict, run_type: str, **kwargs: Any) -> None:
        creates.append({"name": name, "inputs": inputs, "run_type": run_type, **kwargs})

    def update(_self: Client, run_id: object, **kwargs: Any) -> None:
        updates.append({"id": run_id, **kwargs})

    monkeypatch.setattr(Client, "create_run", create)
    monkeypatch.setattr(Client, "update_run", update)
    client = MaskedTracingClient(api_url="http://localhost:1984", auto_batch_tracing=False)
    with tracing_context(enabled=True, client=client), trace("Parent", inputs={"draft": DRAFT}):
        with trace("Child", inputs={"draft": [DRAFT]}, metadata={"excerpt": DRAFT}) as span:
            span.add_outputs({"result": DRAFT})
        with pytest.raises(ValueError, match="Contact"), trace("Failing span"):
            raise ValueError(DRAFT)

    assert len(creates) == len(updates) == 3
    assert_masked(json.dumps(creates, default=str))
    assert_masked(json.dumps(updates, default=str))
    assert any("[EMAIL]" in str(item.get("error")) for item in updates)

    identity = uuid4()
    client.update_run(identity, error=DRAFT)
    assert updates[-1]["id"] == identity
    assert_masked(updates[-1]["error"])
