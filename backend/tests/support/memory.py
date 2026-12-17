from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from app.memory.findings import ReviewFinding
from app.memory.precedents import Precedent

HABIT = ReviewFinding("style:0", "style", "STYLE-012", "headline", "higher")
START = datetime(2026, 12, 1, tzinfo=UTC)


def past(text: str, day: int = 0, review: UUID | None = None) -> Precedent:
    return Precedent(
        review or uuid4(), text, "contradicted", "supported", "Why.", START + timedelta(days=day)
    )
