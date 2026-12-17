"""Tool calls and results round-trip without contacting a provider."""

import pytest

from app.llm.base import LLMOutputError, Usage, usage_listener
from app.llm.tool_calls import ToolDefinition, ToolResultMessage, UserMessage
from tests.support.anthropic import make_client as make_claude
from tests.support.anthropic import message
from tests.support.fakes import FakeLLM
from tests.support.ollama import make_client as make_ollama
from tests.support.ollama import reply

PAPER = ToolDefinition(
    name="get_paper",
    description="Read numbered sentences.",
    input_schema={
        "type": "object",
        "properties": {"doc_id": {"type": "string"}},
        "required": ["doc_id"],
    },
)
QUESTION = UserMessage(text="Find both papers.")


async def test_anthropic_sends_parallel_results_in_one_message() -> None:
    tool_message = message("Looking up papers.", stop_reason="tool_use")
    data = tool_message.model_dump(exclude_none=True)
    data["content"].extend(
        {
            "type": "tool_use",
            "id": f"toolu_{doc_id}",
            "name": PAPER.name,
            "input": {"doc_id": doc_id},
        }
        for doc_id in ("101", "102")
    )
    client, sdk = make_claude(
        [type(tool_message).model_validate(data), message("Here is the evidence.")]
    )
    tracked: list[Usage] = []
    token = usage_listener.set(tracked.append)
    try:
        first = await client.generate_with_tools([QUESTION], [PAPER], system="Cite sources.")
        calls = first.content.tool_calls
        assert first.content.text == "Looking up papers."
        assert [call.id for call in calls] == ["toolu_101", "toolu_102"]
        results = [
            ToolResultMessage(call_id=calls[0].id, name=PAPER.name, text="Sentence 2"),
            ToolResultMessage(call_id=calls[1].id, name=PAPER.name, text="Missing", is_error=True),
        ]
        last = await client.generate_with_tools([QUESTION, first.content, *results], [PAPER])
    finally:
        usage_listener.reset(token)

    assert last.content.text == "Here is the evidence."
    assert last.content.tool_calls == []
    assert tracked == [first.usage, last.usage]
    assert first.usage.cost_usd is not None
    assert sdk.requests[0]["tools"] == [PAPER.model_dump()]
    assert sdk.requests[0]["system"] == "Cite sources."
    assert sdk.requests[1]["messages"][1]["content"] == data["content"]
    assert sdk.requests[1]["messages"][2:] == [
        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_101",
                    "content": "Sentence 2",
                    "is_error": False,
                },
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_102",
                    "content": "Missing",
                    "is_error": True,
                },
            ],
        }
    ]


async def test_ollama_emits_unique_ids_and_sends_named_tool_results() -> None:
    tool_reply = reply("")
    data = tool_reply.model_dump()
    native_calls = [
        {"function": {"name": PAPER.name, "arguments": {"doc_id": doc_id}}}
        for doc_id in ("101", "102")
    ]
    data["message"]["tool_calls"] = native_calls
    client, sdk = make_ollama(
        [type(tool_reply).model_validate(data), reply("Here is the evidence.")]
    )
    first = await client.generate_with_tools(
        [QUESTION], [PAPER], system="Cite sources.", tier="strong"
    )
    calls = first.content.tool_calls
    assert len({call.id for call in calls}) == 2
    assert [call.arguments for call in calls] == [{"doc_id": "101"}, {"doc_id": "102"}]
    results = [
        ToolResultMessage(call_id=calls[0].id, name=PAPER.name, text="Sentence 2"),
        ToolResultMessage(call_id=calls[1].id, name=PAPER.name, text="Missing", is_error=True),
    ]
    last = await client.generate_with_tools([QUESTION, first.content, *results], [PAPER])
    assert last.content.text == "Here is the evidence."
    assert last.content.tool_calls == []
    assert first.usage.cost_usd == 0.0
    assert first.usage.input_tokens == 50
    assert sdk.requests[0]["model"] == first.usage.model == "qwen3:14b"
    assert sdk.requests[0]["messages"][0] == {"role": "system", "content": "Cite sources."}
    assert sdk.requests[0]["tools"][0]["function"]["parameters"] == PAPER.input_schema
    assert sdk.requests[1]["messages"][1:] == [
        {"role": "assistant", "content": "", "tool_calls": native_calls},
        {"role": "tool", "tool_name": PAPER.name, "content": "Sentence 2"},
        {"role": "tool", "tool_name": PAPER.name, "content": "Tool error: Missing"},
    ]


async def test_clients_reject_malformed_tool_replies() -> None:
    claude, _ = make_claude([message("Missing tool use block", stop_reason="tool_use")])
    ollama, _ = make_ollama([reply("")])
    fake = FakeLLM([{"tool_calls": [{"name": PAPER.name, "arguments": []}]}])
    for client in (claude, ollama, fake):
        with pytest.raises(LLMOutputError, match="invalid tool-calling reply"):
            await client.generate_with_tools([QUESTION], [PAPER])


async def test_fake_scripts_tool_request_then_an_answer() -> None:
    fake = FakeLLM(
        [
            {"tool_calls": [{"id": "call_1", "name": PAPER.name, "arguments": {"doc_id": "101"}}]},
            "Found the paper.",
        ]
    )
    first = await fake.generate_with_tools([QUESTION], [PAPER])
    [call] = first.content.tool_calls
    result = ToolResultMessage(call_id=call.id, name=call.name, text="Sentence 2")
    followup = await fake.generate_with_tools([QUESTION, first.content, result], [PAPER])
    assert followup.content.text == "Found the paper."
    assert fake.calls[0].tools == (PAPER,)
    assert fake.calls[1].messages == (QUESTION, first.content, result)
