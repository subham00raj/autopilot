from __future__ import annotations

from autopilot import config as settings
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime
from functools import cached_property
from typing import Any, TypeVar

from openai import (
    APIConnectionError,
    APIStatusError,
    AsyncOpenAI,
    OpenAI,
    RateLimitError,
)

from openai.types.shared.chat_model import ChatModel
from openai.types.shared_params.reasoning import Reasoning

from autopilot.llm.base import BaseChatModel, ChatInput
from autopilot.llm.error import normalize_error, normalize_error_sync
from autopilot.llm.message import (
    AssistantMessage,
    ToolCall,
    UserMessage
)
from autopilot.llm.openai.serializer import OpenAIMessageSerializer
from autopilot.llm.tools import ToolLike, resolve_tools
from autopilot.llm.types import StreamEvent, ThinkingTracker
from autopilot.middleware.base import BaseMiddleware, MiddlewareContext

T = TypeVar("T", bound=Any)

# Stream events that carry model output: the first one marks time to first token.
_OUTPUT_DELTA_EVENTS = frozenset(
    {
        "response.output_text.delta",
        "response.reasoning_summary_text.delta",
        "response.refusal.delta",
        "response.function_call_arguments.delta",
    }
)


def _usage_details(usage: Any) -> dict[str, int]:
    """Flatten OpenAI Responses usage into disjoint token counts.

    The keys are the usage types cost trackers price separately (Langfuse's
    OpenAI price definitions use exactly these). They must not overlap: cost is
    the sum of count x price over all keys, so `input` excludes cached and
    cache-write tokens and `output` excludes reasoning tokens.
    """
    in_details = getattr(usage, "input_tokens_details", None)
    out_details = getattr(usage, "output_tokens_details", None)
    cached = getattr(in_details, "cached_tokens", 0) or 0
    cache_write = getattr(in_details, "cache_write_tokens", 0) or 0
    reasoning = getattr(out_details, "reasoning_tokens", 0) or 0
    input_tokens = usage.input_tokens or 0
    output_tokens = usage.output_tokens or 0

    details = {
        "input": max(input_tokens - cached - cache_write, 0),
        "output": max(output_tokens - reasoning, 0),
        "total": usage.total_tokens or input_tokens + output_tokens,
    }
    if cached:
        details["input_cached_tokens"] = cached
    if cache_write:
        details["input_cache_write_tokens"] = cache_write
    if reasoning:
        details["output_reasoning_tokens"] = reasoning
    return details


def _record_response(ctx: MiddlewareContext, response: Any) -> None:
    """Copy token usage, the served model version and service tier onto the context."""
    ctx.response_model = getattr(response, "model", None)
    usage = getattr(response, "usage", None)
    if usage is not None:
        ctx.usage = _usage_details(usage)
    # The tier that actually served the call (the request may say "auto").
    # Priority and flex calls are priced differently, keyed on this parameter.
    service_tier = getattr(response, "service_tier", None)
    if isinstance(service_tier, str):
        ctx.model_parameters = {**(ctx.model_parameters or {}), "service_tier": service_tier}


def _record_request(ctx: MiddlewareContext, params: dict[str, Any]) -> None:
    """Copy the request's model parameters and offered tool names onto the context."""
    ctx.model_parameters = {
        key: value
        for key, value in params.items()
        if key not in ("model", "tools", "text_format", "input")
    }
    tools = params.get("tools") or []
    ctx.tool_names = [t.get("name", "") for t in tools if isinstance(t, dict)] or None


def _mark_first_output(ctx: MiddlewareContext, event_type: str) -> None:
    if ctx.completion_start_time is None and event_type in _OUTPUT_DELTA_EVENTS:
        ctx.completion_start_time = datetime.now(UTC)


class ChatOpenAI(BaseChatModel):

    def __init__(
        self,
        model: ChatModel,
        temperature: float | None = None,
        reasoning: Reasoning | None = None,
        top_p: float | None = None,
        api_key: str | None = None,
        organization: str | None = None,
        project: str | None = None,
        base_url: str | None = None,
        timeout: float | None = None,
        max_retries: int = 3,
        max_output_tokens: int | None = None,
        middlewares: list[BaseMiddleware] | None = None,
    ) -> None:
        super().__init__(
            model=model,
            temperature=temperature,
            reasoning=reasoning,
            top_p=top_p,
            api_key=api_key or settings.openai_api_key,
            organization=organization,
            project=project,
            base_url=base_url,
            timeout=timeout,
            max_retries=max_retries,
            max_output_tokens=max_output_tokens,
            middlewares=middlewares,
        )

    @property
    def provider(self) -> str:
        return "openai"

    @property
    def name(self) -> str:
        return self.model

    @cached_property
    def aclient(self) -> AsyncOpenAI:
        return AsyncOpenAI(**self._get_client_params())

    @cached_property
    def client(self) -> OpenAI:
        return OpenAI(**self._get_client_params())

    def list_models(self) -> list[str]:
        return [model.id for model in self.client.models.list().data]

    def _get_client_params(self) -> dict[str, Any]:
        return {
            key: value
            for key, value in {
                "api_key": self.api_key,
                "organization": self.organization,
                "project": self.project,
                "base_url": self.base_url,
                "timeout": self.timeout,
                "max_retries": self.max_retries,
            }.items()
            if value is not None
        }

    def _get_model_params(self, **overrides: Any) -> dict[str, Any]:
        params = {
            "model": self.model,
            "temperature": self.temperature,
            "reasoning": self.reasoning,
            "top_p": self.top_p,
            "max_output_tokens": self.max_output_tokens,
        }
        params = {key: value for key, value in params.items() if value is not None}
        params.update(overrides)
        return params

    def _error_boundary(self):
        return normalize_error(
            model=self.name,
            rate_limit_exc=RateLimitError,
            connection_exc=APIConnectionError,
            status_exc=APIStatusError,
        )

    def _error_boundary_sync(self):
        return normalize_error_sync(
            model=self.name,
            rate_limit_exc=RateLimitError,
            connection_exc=APIConnectionError,
            status_exc=APIStatusError,
        )

    @staticmethod
    def serialize(messages: ChatInput) -> list[dict[str, Any]]:
        if isinstance(messages, str):
            messages = [UserMessage(content=messages)]
        return OpenAIMessageSerializer.serialize_messages(messages)

    @staticmethod
    def _apply_tools(params: dict[str, Any], tools: list[ToolLike] | None) -> None:
        tool_specs = resolve_tools(tools)
        if tool_specs:
            params["tools"] = OpenAIMessageSerializer.serialize_tools(tool_specs)

    @staticmethod
    def _parse_output_message(response: Any) -> AssistantMessage:
        """Convert Responses output items into the provider-neutral message type."""
        tool_calls: list[ToolCall] = []
        text_parts: list[str] = []

        for item in getattr(response, "output", None) or []:
            item_type = getattr(item, "type", None)

            if item_type == "function_call":
                tool_calls.append(
                    ToolCall(
                        id=item.call_id,
                        name=item.name,
                        arguments=item.arguments or "{}",
                    )
                )
                continue

            if item_type == "message":
                for part in getattr(item, "content", None) or []:
                    if getattr(part, "type", None) == "output_text":
                        text = getattr(part, "text", None)
                        if text:
                            text_parts.append(text)

        return AssistantMessage(
            content="".join(text_parts) or None,
            tool_calls=tool_calls,
        )

    async def ainvoke(
        self,
        messages: ChatInput,
        output_format: type[T] | None = None,
        tools: list[ToolLike] | None = None,
        **kwargs: Any,
    ) -> T | AssistantMessage:
        async with self._run_amiddlewares("ainvoke", messages, kwargs) as ctx:
            async with self._error_boundary():
                params = self._get_model_params(**kwargs)
                self._apply_tools(params, tools)
                _record_request(ctx, params)
                serialized_messages = self.serialize(messages)

                if output_format is None:
                    response = await self.aclient.responses.create(
                        input=serialized_messages,
                        **params,
                    )
                    _record_response(ctx, response)
                    result = self._parse_output_message(response)
                    ctx.result = result
                    return result

                response = await self.aclient.responses.parse(
                    input=serialized_messages,
                    text_format=output_format,
                    **params,
                )
                _record_response(ctx, response)
                result = response.output_parsed
                ctx.result = result
                return result

    async def astream(
        self,
        messages: ChatInput,
        output_format: type[T] | None = None,
        tools: list[ToolLike] | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[StreamEvent]:
        async with self._run_amiddlewares("astream", messages, kwargs) as ctx:
            async with self._error_boundary():
                params = self._get_model_params(**kwargs)
                if output_format is not None:
                    params["text_format"] = output_format
                self._apply_tools(params, tools)
                _record_request(ctx, params)
                serialized_messages = self.serialize(messages)

                async with self.aclient.responses.stream(
                    input=serialized_messages,
                    **params,
                ) as stream:
                    thinking = ThinkingTracker()
                    async for event in stream:
                        _mark_first_output(ctx, event.type)
                        step = thinking.feed(event)
                        if step is not None:
                            yield step

                        if event.type == "response.created":
                            yield StreamEvent(type="status", content="started")
                        elif event.type == "response.output_item.added":
                            item = event.item
                            if item.type == "message":
                                yield StreamEvent(type="status", content="writing")
                            elif item.type == "function_call":
                                yield StreamEvent(
                                    type="tool_call_start",
                                    tool_name=item.name,
                                    tool_call_id=item.call_id,
                                )
                        elif event.type == "response.output_item.done":
                            item = event.item
                            if item.type == "function_call":
                                yield StreamEvent(
                                    type="tool_call_done",
                                    tool_name=item.name,
                                    tool_call_id=item.call_id,
                                    arguments=item.arguments or "{}",
                                )
                        elif event.type == "response.reasoning_summary_text.delta":
                            yield StreamEvent(type="reasoning", content=event.delta)
                        elif event.type == "response.output_text.delta":
                            yield StreamEvent(type="text", content=event.delta)
                        elif event.type == "response.refusal.delta":
                            yield StreamEvent(type="refusal", content=event.delta)
                        elif event.type == "response.function_call_arguments.delta":
                            yield StreamEvent(
                                type="tool_call_delta",
                                arguments=event.delta,
                                data=event,
                            )

                    final_response = await stream.get_final_response()
                    _record_response(ctx, final_response)

                    if output_format is not None:
                        parsed = getattr(final_response, "output_parsed", None)
                        ctx.result = parsed
                        yield StreamEvent(type="completed", data=parsed)
                        return

                    assistant_message = self._parse_output_message(final_response)
                    ctx.result = assistant_message
                    yield StreamEvent(type="completed", data=assistant_message)

    def invoke(
        self,
        messages: ChatInput,
        output_format: type[T] | None = None,
        tools: list[ToolLike] | None = None,
        **kwargs: Any,
    ) -> T | AssistantMessage:
        with self._run_middlewares_sync("invoke", messages, kwargs) as ctx:
            with self._error_boundary_sync():
                params = self._get_model_params(**kwargs)
                self._apply_tools(params, tools)
                _record_request(ctx, params)
                serialized_messages = self.serialize(messages)

                if output_format is None:
                    response = self.client.responses.create(
                        input=serialized_messages,
                        **params,
                    )
                    _record_response(ctx, response)
                    result = self._parse_output_message(response)
                    ctx.result = result
                    return result

                response = self.client.responses.parse(
                    input=serialized_messages,
                    text_format=output_format,
                    **params,
                )
                _record_response(ctx, response)
                result = response.output_parsed
                ctx.result = result
                return result

    def stream(
        self,
        messages: ChatInput,
        output_format: type[T] | None = None,
        tools: list[ToolLike] | None = None,
        **kwargs: Any,
    ) -> Iterator[StreamEvent]:
        with self._run_middlewares_sync("stream", messages, kwargs) as ctx:
            with self._error_boundary_sync():
                params = self._get_model_params(**kwargs)
                if output_format is not None:
                    params["text_format"] = output_format
                self._apply_tools(params, tools)
                _record_request(ctx, params)
                serialized_messages = self.serialize(messages)

                with self.client.responses.stream(
                    input=serialized_messages,
                    **params,
                ) as stream:
                    thinking = ThinkingTracker()
                    for event in stream:
                        _mark_first_output(ctx, event.type)
                        step = thinking.feed(event)
                        if step is not None:
                            yield step

                        if event.type == "response.created":
                            yield StreamEvent(type="status", content="started")
                        elif event.type == "response.output_item.added":
                            item = event.item
                            if item.type == "message":
                                yield StreamEvent(type="status", content="writing")
                            elif item.type == "function_call":
                                yield StreamEvent(
                                    type="tool_call_start",
                                    tool_name=item.name,
                                    tool_call_id=item.call_id,
                                )
                        elif event.type == "response.output_item.done":
                            item = event.item
                            if item.type == "function_call":
                                yield StreamEvent(
                                    type="tool_call_done",
                                    tool_name=item.name,
                                    tool_call_id=item.call_id,
                                    arguments=item.arguments or "{}",
                                )
                        elif event.type == "response.reasoning_summary_text.delta":
                            yield StreamEvent(type="reasoning", content=event.delta)
                        elif event.type == "response.output_text.delta":
                            yield StreamEvent(type="text", content=event.delta)
                        elif event.type == "response.refusal.delta":
                            yield StreamEvent(type="refusal", content=event.delta)
                        elif event.type == "response.function_call_arguments.delta":
                            yield StreamEvent(
                                type="tool_call_delta",
                                arguments=event.delta,
                                data=event,
                            )

                    final_response = stream.get_final_response()
                    _record_response(ctx, final_response)

                    if output_format is not None:
                        parsed = getattr(final_response, "output_parsed", None)
                        ctx.result = parsed
                        yield StreamEvent(type="completed", data=parsed)
                        return

                    assistant_message = self._parse_output_message(final_response)
                    ctx.result = assistant_message
                    yield StreamEvent(type="completed", data=assistant_message)


if __name__ == "__main__":

    import asyncio

    async def main():
        chat_model = ChatOpenAI(
            model="gpt-5",
            reasoning={"effort": "medium", "summary": "auto"},
        )

        messages = [
            UserMessage(
                content="Plan a 5-day Japan itinerary on a budget, then compare "
                "it with a 5-day Thailand one. Think it through carefully."
            )
        ]

        async for event in chat_model.astream(messages):
            if event.type == "status":
                print(f"\n[{event.content}...]", flush=True)
            elif event.type == "reasoning_step":
                print(f"\n  • {event.content}", flush=True)
            elif event.type == "reasoning_done":
                print(f"\n[Thought for {event.data['seconds']}s]", flush=True)
            elif event.type == "text":
                print(event.content, end="", flush=True)
            elif event.type == "tool_call_start":
                print(f"\n[calling tool: {event.tool_name}]", flush=True)
            elif event.type == "tool_call_done":
                print(f"[tool ready: {event.tool_name}({event.arguments})]", flush=True)
        print()

    asyncio.run(main())