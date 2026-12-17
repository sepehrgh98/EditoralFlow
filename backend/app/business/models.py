from hashlib import sha256
from typing import Literal
from uuid import uuid4

from pydantic import Field

from app.retrieval.corpus import Document


class Source(Document):
    doc_id: str = Field(default_factory=lambda: str(uuid4()))
    kind: Literal["html", "pdf", "paste"]
    address: str | None = None
    warnings: list[str] = Field(default_factory=list)
    read_status: Literal["ok", "failed", "empty"] = "ok"

    @property
    def fingerprint(self) -> str:
        return sha256("\n".join(self.sentences).encode()).hexdigest()
