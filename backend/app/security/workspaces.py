"""Request scope shared by HTTP handlers and the review-backed assistant tools."""

import hashlib
import hmac
from contextvars import ContextVar
from dataclasses import dataclass
from secrets import token_bytes
from uuid import UUID


@dataclass(frozen=True)
class WorkspaceScope:
    workspace_id: UUID | None = None
    admin: bool = False
    editor_id: UUID | None = None
    editor_email: str | None = None


workspace_scope: ContextVar[WorkspaceScope | None] = ContextVar("workspace_scope", default=None)


def workspace_id() -> UUID | None:
    scope = workspace_scope.get()
    return scope.workspace_id if scope is not None else None


def restricted() -> bool:
    scope = workspace_scope.get()
    return scope is not None and not scope.admin


def guest() -> bool:
    scope = workspace_scope.get()
    return scope is not None and not scope.admin and scope.editor_id is None


class NoMemoryOwner(Exception):
    """Guests and the demo admin have no editor memory."""


def memory_owner(demo_mode: bool) -> UUID | None:
    """The signed-in editor, or None for the single local user."""
    if not demo_mode:
        return None
    scope = workspace_scope.get()
    if scope is None or scope.admin or scope.editor_id is None:
        raise NoMemoryOwner
    return scope.editor_id


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def hash_password(password: str) -> str:
    salt = token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"{salt.hex()}${digest.hex()}"


def valid_password(password: str, encoded: str) -> bool:
    try:
        salt_text, expected_text = encoded.split("$", 1)
        salt = bytes.fromhex(salt_text)
        expected = bytes.fromhex(expected_text)
        if len(salt) != 16 or len(expected) != 32:
            return False
        actual = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    except ValueError:
        return False
    return hmac.compare_digest(expected, actual)
