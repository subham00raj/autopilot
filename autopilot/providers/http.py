"""HTTP streaming utilities. Retries stop once an event has been delivered."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Sequence
from typing import Any

import httpx

from autopilot.core.events import Error, ProviderEvent
from autopilot.core.messages import GenerationParams, Message, ToolDefinition


async def sse_data(response: httpx.Response) -> AsyncIterator[str]:
    data: list[str] = []
    async for line in response.aiter_lines():
        if not line:
            if data:
                yield "\n".join(data)
                data = []
        elif line.startswith("data:"):
            data.append(line[5:].lstrip(" "))
    if data:
        yield "\n".join(data)


class HTTPProvider:
    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        retries: int = 2,
        backoff: float = 0.25,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.transport = transport
        self.retries = retries
        self.backoff = backoff

    async def _request(
        self,
        path: str,
        body: dict[str, Any],
        headers: dict[str, str],
        decode: Callable[[httpx.Response], AsyncIterator[ProviderEvent]],
    ) -> AsyncIterator[ProviderEvent]:
        emitted = False
        for attempt in range(self.retries + 1):
            try:
                async with httpx.AsyncClient(
                    transport=self.transport,
                    timeout=httpx.Timeout(120, connect=10),
                    follow_redirects=False,
                    trust_env=False,
                ) as client:
                    async with client.stream(
                        "POST",
                        self.base_url + path,
                        json=body,
                        headers=headers,
                    ) as response:
                        response.raise_for_status()
                        async for event in decode(response):
                            emitted = True
                            yield event
                return
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                status = (
                    exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                )
                retryable = (
                    isinstance(exc, httpx.TransportError)
                    or status in (408, 429)
                    or (status is not None and status >= 500)
                )
                if retryable and not emitted and attempt < self.retries:
                    await asyncio.sleep(self.backoff * 2**attempt)
                    continue
                # Never log response bodies, headers, API keys or exception URLs.
                yield Error(
                    code="provider_http"
                    if isinstance(exc, httpx.HTTPError)
                    else "provider_protocol",
                    message=f"Provider request failed (HTTP {status})."
                    if status
                    else "Provider connection or stream format failed.",
                    retryable=retryable,
                )
                return

    def stream(
        self,
        messages: Sequence[Message],
        tools: Sequence[ToolDefinition],
        system: str,
        params: GenerationParams,
    ) -> AsyncIterator[ProviderEvent]:
        raise NotImplementedError


def parse_arguments(raw: str) -> dict[str, Any]:
    arguments = json.loads(raw or "{}")
    if not isinstance(arguments, dict):
        raise ValueError("Tool arguments must be an object")
    return arguments
