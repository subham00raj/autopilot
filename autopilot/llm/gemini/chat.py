import settings
from collections.abc import AsyncIterator
from typing import Any, TypeVar, overload

from pydantic import BaseModel
from google import genai
from google.genai import types

from autopilot.llm.base import BaseChatModel, ChatInput, Message
from autopilot.llm.error import normalize_error
from autopilot.middleware.base import BaseMiddleware

T = TypeVar("T", bound=BaseModel)


class ChatGemini(BaseChatModel):
    def __init__(
        self,
        model: str,
        temperature: float | None = 0.2,
        reasoning: Any | None = None,
        top_p: float | None = None,
        max_output_tokens: int | None = 2048,
        api_key: str | None = settings.gemini_api_key,
        project: str | None = None,
        enterprise: bool | None = None,
        vertexai: bool | None = None,
        credentials: Any | None = None,
        location: str | None = None,
        middlewares: list[BaseMiddleware] | None = None,
    ) -> None:

        # Client Params
        self.api_key = api_key
        self.vertexai = vertexai
        self.project = project
        self.location = location
        self.enterprise = enterprise
        self.credentials = credentials

        # Model Params
        self.model = model
        self.temperature = temperature
        self.reasoning = reasoning
        self.top_p = top_p
        self.max_output_tokens = max_output_tokens
        self.middlewares = middlewares or []

    @property
    def provider(self) -> str:
        return "gemini"

    @property
    def name(self) -> str:
        return self.model

    def _get_client_params(self) -> dict[str, Any]:
        params = {
            "api_key": self.api_key,
            "vertexai": self.vertexai,
            "project": self.project,
            "location": self.location,
            "enterprise": self.enterprise,
            "credentials": self.credentials
        }
        return {key: value for key, value in params.items() if value is not None}

    def _get_model_params(self, **overrides: Any) -> dict[str, Any]:
        params: dict[str, Any] = {
            "model": self.model,
            "top_p": self.top_p,
            "max_output_tokens": self.max_output_tokens,
        }
        params = {key: value for key, value in params.items() if value is not None}
        params.update(overrides)
        return params

    def get_client(self) -> genai.Client:
        return genai.Client(**self._get_client_params)

    def _error_boundary(self):
        return normalize_error(
            model=self.name,
            rate_limit_exc=Exception,
            connection_exc=Exception,
            status_exc=Exception,
        )

    @overload
    async def ainvoke(
        self,
        messages: ChatInput,
        output_format: None = None,
        **kwargs: Any,
    ) -> str: ...

    @overload
    async def ainvoke(
        self,
        messages: ChatInput,
        output_format: type[T],
        **kwargs: Any,
    ) -> T: ...

    async def ainvoke(
        self,
        messages: ChatInput,
        output_format: type[T] | None = None,
        **kwargs: Any,
    ) -> T | str:

        client = self.get_client()
        response = client.interactions.create()

    async def astream(
    self,
    messages: ChatInput,
    output_format: type[T] | None = None,
    **kwargs: Any,
) -> AsyncIterator[str | T]:

        async with self._run_middlewares("astream", messages, kwargs) as ctx:
            async with self._error_boundary():
                client = self.get_client()
                params = self._get_model_params(**kwargs)

                if output_format is not None:
                    params["text_format"] = output_format

                chunks: list[str] = []
                async with client.responses.stream(input=messages, **params) as stream:
                    thinking = False
                    async for event in stream:
                        if event.type == "response.reasoning_summary_text.delta":
                            if not thinking:
                                thinking = True
                                yield "<thinking>\n"
                            yield event.delta

                        elif event.type == "response.output_text.delta":
                            if thinking:
                                thinking = False
                                yield "\n</thinking>\n\n"
                            chunks.append(event.delta)
                            yield event.delta

                        elif event.type == "response.refusal.delta":
                            if thinking:
                                thinking = False
                                yield "\n</thinking>\n\n"
                            yield event.delta

                    if thinking:
                        yield "\n</thinking>\n\n"

                    if output_format is not None:
                        final_response = await stream.get_final_response()
                        parsed = getattr(final_response, "output_parsed", None)
                        if parsed is not None:
                            ctx.result = parsed
                            yield parsed
                            return

                ctx.result = "".join(chunks)




if __name__ == "__main__":
    import asyncio

    class TestResponse(BaseModel):
        message: str
        confidence: float

    async def main():
        chat_model = ChatGemini(
            model="gemini-3.5-flash",
            reasoning={"budget": 1024},
        )

        messages = "explain markov chain in 50 words"
        final_response = ""

        print("--- STREAMING RESPONSE ---")
        async for chunk in chat_model.astream(messages):
            print(chunk, end="", flush=True)
            final_response += chunk

        print("\n\n--- FINAL OUTPUT ---")
        print(final_response)

    asyncio.run(main())