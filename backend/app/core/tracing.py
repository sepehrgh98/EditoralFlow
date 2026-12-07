"""Opt-in LangSmith tracing with personal identifiers masked before upload."""

from contextlib import nullcontext
from functools import cache
from typing import Any
from uuid import UUID

from langsmith import Client, tracing_context
from langsmith.client import RUN_TYPE_T
from langsmith.utils import tracing_is_enabled

from app.security.pii import mask_text, mask_value

_RUN_CONTENT = ("inputs", "outputs", "error", "events", "extra", "tags", "name")


def _mask_run_fields(fields: dict[str, Any]) -> dict[str, Any]:
    # Routing and authentication fields are transport data, not trace content.
    return {
        key: mask_value(value) if key in _RUN_CONTENT else value for key, value in fields.items()
    }


class MaskedTracingClient(Client):
    def create_run(
        self, name: str, inputs: dict[str, Any], run_type: RUN_TYPE_T, **kwargs: Any
    ) -> None:
        super().create_run(
            mask_text(name), mask_value(inputs), run_type, **_mask_run_fields(kwargs)
        )

    def update_run(self, run_id: str | UUID, **kwargs: Any) -> None:
        super().update_run(run_id, **_mask_run_fields(kwargs))


@cache
def tracing_client() -> Client:
    """Share the masked client between graph runs and nested spans."""
    return MaskedTracingClient()


def graph_tracing():
    """Send the graph run and its nested spans through the shared client when tracing is on."""
    if tracing_is_enabled():
        return tracing_context(client=tracing_client())
    return nullcontext()
