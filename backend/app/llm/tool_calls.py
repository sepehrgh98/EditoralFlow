"""Provider-neutral conversation turns for client-side tool calling."""

from pydantic import BaseModel, Field, JsonValue, model_validator


class ToolDefinition(BaseModel):
    name: str = Field(min_length=1)
    description: str
    input_schema: dict[str, JsonValue]


class ToolCall(BaseModel):
    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    arguments: dict[str, JsonValue]


class UserMessage(BaseModel):
    text: str = Field(min_length=1)


class AssistantMessage(BaseModel):
    text: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_content(self) -> "AssistantMessage":
        if not self.text.strip() and not self.tool_calls:
            raise ValueError("Assistant reply must contain text or tool calls.")
        if len({call.id for call in self.tool_calls}) != len(self.tool_calls):
            raise ValueError("Tool call IDs must be unique within an assistant reply.")
        return self


class ToolResultMessage(BaseModel):
    call_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    text: str
    is_error: bool = False


type ToolMessage = UserMessage | AssistantMessage | ToolResultMessage
