from typing import Any

from anthropic.types import Message

from app.core.config import Settings
from app.llm.anthropic import AnthropicClient


def message(
    text: str, stop_reason: str = "end_turn", tokens: tuple[int, int] = (100, 20)
) -> Message:
    return Message.model_validate(
        {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude-haiku-5-5",
            "content": [{"type": "text", "text": text}],
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": tokens[0], "output_tokens": tokens[1]},
        }
    )


class FakeMessages:
    def __init__(self, replies: list[Message | Exception]) -> None:
        self.replies = replies
        self.requests: list[dict[str, Any]] = []

    async def create(self, **kwargs: Any) -> Message:
        self.requests.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class FakeSDK:
    def __init__(self, replies: list[Message | Exception]) -> None:
        self.messages = FakeMessages(replies)


def anthropic_settings(**overrides: Any) -> Settings:
    """Settings for the Anthropic provider, without reading backend/.env."""
    values = {"llm_provider": "anthropic", "anthropic_api_key": "k", **overrides}
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def make_client(replies: list[Message | Exception]) -> tuple[AnthropicClient, FakeMessages]:
    settings = anthropic_settings()
    sdk = FakeSDK(replies)
    return AnthropicClient(settings, sdk=sdk), sdk.messages  # type: ignore[arg-type]
