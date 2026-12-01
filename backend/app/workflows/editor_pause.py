"""Pause a prepared review until its editor makes a decision."""

from langgraph.types import interrupt
from pydantic import TypeAdapter

from app.models.editor_decision import EditorDecision, SendBackDecision
from app.workflows.state import ReviewState, ReviewUpdate

_DECISION = TypeAdapter(EditorDecision)


def await_editor(state: ReviewState) -> ReviewUpdate:
    decision = _DECISION.validate_python(interrupt({"status": "waiting_for_editor"}))
    if isinstance(decision, SendBackDecision):
        return {"decision_status": "revising", "revision_notes": decision.notes}
    return {"decision_status": "approved" if decision.action == "approve" else "rejected"}
