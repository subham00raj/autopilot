"""Validated events shared by providers, persistence and renderers."""

from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, Field

from autopilot.core.messages import Message, ToolCallBlock


class TextDelta(BaseModel):
    type: Literal["text_delta"] = "text_delta"
    text: str


class ThinkingDelta(BaseModel):
    type: Literal["thinking_delta"] = "thinking_delta"
    text: str


class ToolCallStart(BaseModel):
    type: Literal["tool_call_start"] = "tool_call_start"
    call_id: str
    name: str


class ToolCallDelta(BaseModel):
    type: Literal["tool_call_delta"] = "tool_call_delta"
    call_id: str
    arguments: str


class ToolCallEnd(BaseModel):
    type: Literal["tool_call_end"] = "tool_call_end"
    call: ToolCallBlock


class Usage(BaseModel):
    type: Literal["usage"] = "usage"
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cost_usd: float | None = Field(default=None, ge=0)


class Stop(BaseModel):
    type: Literal["stop"] = "stop"
    reason: str


class Error(BaseModel):
    type: Literal["error"] = "error"
    code: str
    message: str
    retryable: bool = False


ProviderEvent = Annotated[
    TextDelta | ThinkingDelta | ToolCallStart | ToolCallDelta | ToolCallEnd | Usage | Stop | Error,
    Field(discriminator="type"),
]


class RunStarted(BaseModel):
    type: Literal["run_started"] = "run_started"
    provider: str
    model: str


class MessageCommitted(BaseModel):
    type: Literal["message_committed"] = "message_committed"
    message: Message


class RunFinished(BaseModel):
    type: Literal["run_finished"] = "run_finished"
    status: Literal["completed", "cancelled", "failed"]


class WarningEvent(BaseModel):
    type: Literal["warning"] = "warning"
    message: str


EventPayload = Annotated[
    TextDelta
    | ThinkingDelta
    | ToolCallStart
    | ToolCallDelta
    | ToolCallEnd
    | Usage
    | Stop
    | Error
    | RunStarted
    | MessageCommitted
    | RunFinished
    | WarningEvent,
    Field(discriminator="type"),
]


class EventEnvelope(BaseModel):
    schema_version: Literal[1] = 1
    event_id: str = Field(default_factory=lambda: uuid4().hex)
    session_id: str
    run_id: str
    sequence: int
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    payload: EventPayload
