from contextlib import AsyncExitStack, asynccontextmanager
from collections.abc import AsyncGenerator, AsyncIterator
from typing import Any, Literal, TypeVar, overload
from pydantic import BaseModel, Field
from autopilot.middleware.base import BaseMiddleware, MiddlewareContext

T = TypeVar("T", bound=BaseModel)


class ToolCall(BaseModel):
    """A single tool invocation requested by the model."""
    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class Message(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str | None = None
    tool_calls: list[ToolCall] | None = None
    """Set on an assistant message that requests tool calls."""
    tool_call_id: str | None = None
    """Set on a tool-role message: which tool_call this is a result for."""
    name: str | None = None
    """Set on a tool-role message: the name of the tool that produced it."""


class ChatResponse(BaseModel):
    """Unified result of a tool-enabled `ainvoke` call, across all providers."""
    content: str | None = None
    tool_calls: list[ToolCall] = Field(default_factory=list)
    stop_reason: Literal["end_turn", "tool_use", "max_tokens"]


ChatInput = str | list[Message] | list[dict[str, Any]]


class BaseChatModel:
    def __init__(
        self,
        model: str,
        temperature: float | None = 0.2,
        reasoning: Any | None = None,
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
        self.model = model
        self.temperature = temperature
        self.reasoning = reasoning
        self.top_p = top_p
        self.max_output_tokens = max_output_tokens

        self.api_key = api_key
        self.organization = organization
        self.project = project
        self.base_url = base_url
        self.timeout = timeout
        self.max_retries = max_retries
        self.middlewares = middlewares or []

        if self.api_key is None:
            raise ValueError("API key must be provided.")

    def _error_boundary(self):
        raise NotImplementedError

    @asynccontextmanager
    async def _run_middlewares(
        self,
        method: str,
        messages: "ChatInput",
        params: dict[str, Any],
    ) -> AsyncGenerator[MiddlewareContext, None]:
        """Runs `ainvoke`/`astream` through the configured middleware stack."""
        ctx = MiddlewareContext(
            provider=self.provider,
            model=self.model,
            method=method,
            messages=messages,
            params=params,
        )
        async with AsyncExitStack() as stack:
            for middleware in self.middlewares:
                await stack.enter_async_context(middleware(ctx))
            yield ctx

    @property
    def provider(self) -> str:
        """Return the model provider name."""
        return "base"

    @property
    def name(self) -> str:
        return self.model

    @property
    def model_name(self) -> str:
        return self.model

    @staticmethod
    def _validate_tools_and_output_format(
        tools: list[dict[str, Any]] | None,
        output_format: Any,
    ) -> None:
        if tools and output_format is not None:
            raise ValueError(
                "`tools` and `output_format` are mutually exclusive - a tool-calling "
                "turn returns a ChatResponse, structured output only applies to a "
                "final, tool-free answer."
            )

    @overload
    async def ainvoke(
        self,
        messages: ChatInput,
        output_format: None = None,
        tools: None = None,
        **kwargs: Any,
    ) -> str:
        ...

    @overload
    async def ainvoke(
        self,
        messages: ChatInput,
        output_format: type[T],
        tools: None = None,
        **kwargs: Any,
    ) -> T:
        ...

    @overload
    async def ainvoke(
        self,
        messages: ChatInput,
        output_format: None = None,
        *,
        tools: list[dict[str, Any]],
        **kwargs: Any,
    ) -> ChatResponse:
        ...

    async def ainvoke(
        self,
        messages: ChatInput,
        output_format: type[T] | None = None,
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> T | str | ChatResponse:
        raise NotImplementedError

    async def astream(
        self,
        messages: ChatInput,
        output_format: type[T] | None = None,
        tools: list[dict[str, Any]] | None = None,
        **kwargs: Any,
    ) -> AsyncIterator[str | T | ChatResponse]:
        """
        Streams text chunks as they arrive. When `tools` is set, the final
        yielded item is a `ChatResponse` (mirrors the `output_format` final-item
        convention) carrying any tool calls the model requested - everything
        yielded before that is incremental text.
        """
        raise NotImplementedError
        yield
