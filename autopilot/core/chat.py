"""A persisted streaming chat turn. Tool execution arrives in milestone 2."""

import asyncio
from collections.abc import AsyncIterator
from uuid import uuid4

from autopilot.core.events import (
    Error,
    EventEnvelope,
    EventPayload,
    MessageCommitted,
    RunFinished,
    RunStarted,
    Stop,
    TextDelta,
    ToolCallEnd,
    WarningEvent,
)
from autopilot.core.messages import ContentBlock, GenerationParams, Message, TextBlock
from autopilot.memory.store import ConversationStore
from autopilot.providers.base import LLMProvider


async def chat_turn(
    store: ConversationStore,
    session_id: str,
    provider: LLMProvider,
    provider_name: str,
    params: GenerationParams,
    text: str,
    *,
    system: str = "You are Autopilot, a helpful local-first assistant.",
) -> AsyncIterator[EventEnvelope]:
    run_id = uuid4().hex
    sequence = 0

    def emit(payload: EventPayload) -> EventEnvelope:
        nonlocal sequence
        sequence += 1
        event = EventEnvelope(
            session_id=session_id, run_id=run_id, sequence=sequence, payload=payload
        )
        store.record(event)
        return event

    user = Message(role="user", parent_id=store.head(session_id), content=[TextBlock(text=text)])
    store.append(session_id, user)
    yield emit(RunStarted(provider=provider_name, model=params.model))
    yield emit(MessageCommitted(message=user))
    parts: list[str] = []
    calls: list[ContentBlock] = []
    status: str = "failed"
    stopped = False
    try:
        async for event in provider.stream(store.history(session_id), [], system, params):
            if isinstance(event, TextDelta):
                parts.append(event.text)
            elif isinstance(event, ToolCallEnd):
                calls.append(event.call)
            elif isinstance(event, Error):
                yield emit(event)
                break
            elif isinstance(event, Stop):
                stopped = True
                status = "completed"
            yield emit(event)
        if not stopped and status != "completed":
            yield emit(
                WarningEvent(
                    message="Response incomplete; partial text remains in the event trace."
                )
            )
        if status == "completed":
            content: list[ContentBlock] = [TextBlock(text="".join(parts)), *calls]
            assistant = Message(role="assistant", parent_id=user.id, content=content)
            store.append(session_id, assistant)
            yield emit(MessageCommitted(message=assistant))
            if calls:
                yield emit(
                    WarningEvent(message="Tool execution is available starting in milestone 2.")
                )
    except asyncio.CancelledError:
        emit(RunFinished(status="cancelled"))
        raise
    except Exception:
        yield emit(
            Error(
                code="chat_failed",
                message="Chat failed; no incomplete assistant message was committed.",
            )
        )
    yield emit(RunFinished(status="completed" if status == "completed" else "failed"))
