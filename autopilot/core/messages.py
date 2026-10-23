"""Provider-independent, persistable conversation types."""

from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, Field, JsonValue


class TextBlock(BaseModel):
    type: Literal["text"] = "text"
    text: str


class ImageBlock(BaseModel):
    type: Literal["image"] = "image"
    attachment_id: str
    mime_type: str


class ToolCallBlock(BaseModel):
    type: Literal["tool_call"] = "tool_call"
    call_id: str
    name: str
    arguments: dict[str, JsonValue]


class ToolResultBlock(BaseModel):
    type: Literal["tool_result"] = "tool_result"
    call_id: str
    content: str
    is_error: bool = False
    truncated: bool = False
    untrusted: Literal[True] = True


ContentBlock = Annotated[
    TextBlock | ImageBlock | ToolCallBlock | ToolResultBlock,
    Field(discriminator="type"),
]


class Message(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex)
    parent_id: str | None = None
    role: Literal["system", "user", "assistant", "tool"]
    content: list[ContentBlock]
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    pinned: bool = False

    @property
    def text(self) -> str:
        return "".join(block.text for block in self.content if isinstance(block, TextBlock))


class ToolDefinition(BaseModel):
    name: str
    description: str
    parameters: dict[str, JsonValue]
    is_read_only: bool = False
    requires_permission: bool = True


class GenerationParams(BaseModel):
    model: str
    temperature: float = Field(default=0.7, ge=0, le=2)
    max_tokens: int = Field(default=2048, gt=0)
