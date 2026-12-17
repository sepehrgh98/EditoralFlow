from typing import Any

from ollama import ChatResponse

from app.core.config import Settings
from app.llm.ollama import OllamaClient


def reply(
    content: str, done_reason: str = "stop", tokens: tuple[int, int] = (50, 10)
) -> ChatResponse:
    return ChatResponse.model_validate(
        {
            "model": "qwen3:8b",
            "message": {"role": "assistant", "content": content},
            "done": True,
            "done_reason": done_reason,
            "prompt_eval_count": tokens[0],
            "eval_count": tokens[1],
        }
    )


class FakeOllama:
    def __init__(self, replies: list[ChatResponse | Exception]) -> None:
        self.replies = replies
        self.requests: list[dict[str, Any]] = []

    async def chat(self, **kwargs: Any) -> ChatResponse:
        self.requests.append(kwargs)
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def make_client(
    replies: list[ChatResponse | Exception], **settings: Any
) -> tuple[OllamaClient, FakeOllama]:
    sdk = FakeOllama(replies)
    client = OllamaClient(Settings(_env_file=None, **settings), sdk=sdk)  # type: ignore[arg-type,call-arg]
    return client, sdk
