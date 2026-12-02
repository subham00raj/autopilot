from contextlib import asynccontextmanager, contextmanager
from collections.abc import AsyncGenerator, Generator
from autopilot.llm.exception import (
    ModelError,
    ModelProviderError,
    ModelRateLimitError
)


def _map_error(
    e: Exception,
    model: str,
    rate_limit_exc: type[Exception],
    connection_exc: type[Exception],
    status_exc: type[Exception],
) -> ModelError:
    if isinstance(e, rate_limit_exc):
        return ModelRateLimitError(message=str(e), model=model)
    if isinstance(e, connection_exc):
        return ModelProviderError(message=str(e), model=model)
    if isinstance(e, status_exc):
        return ModelProviderError(
            message=str(e),
            status_code=getattr(e, "status_code", 502),
            model=model,
        )
    return ModelProviderError(message=str(e), model=model)


@asynccontextmanager
async def normalize_error(
    model: str,
    rate_limit_exc: type[Exception],
    connection_exc: type[Exception],
    status_exc: type[Exception],
) -> AsyncGenerator[None, None]:
    """
    Catch provider-SDK exceptions raised inside the wrapped block and
    re-raise them as this project's ModelError hierarchy.

    Shared by the OpenAI async and synchronous implementations —
    each subclass just passes in its own SDK's exception types.

    Works for both a coroutine body and an async-generator body
    (i.e. it stays active across `yield` points), so it can wrap
    streaming methods as well as single-shot invoke methods.

    NOTE: `status_exc` instances are expected to expose a
    `.status_code` attribute (true for openai.APIStatusError et al.).
    If a provider's status error doesn't have one, adjust the mapping
    below or fall back to ModelProviderError's default status_code.
    """
    try:
        yield
    except ModelError:
        # Already one of ours (e.g. raised deliberately mid-stream) —
        # don't re-wrap it.
        raise
    except (rate_limit_exc, connection_exc, status_exc, Exception) as e:
        raise _map_error(e, model, rate_limit_exc, connection_exc, status_exc) from e


@contextmanager
def normalize_error_sync(
    model: str,
    rate_limit_exc: type[Exception],
    connection_exc: type[Exception],
    status_exc: type[Exception],
) -> Generator[None, None, None]:
    """Sync counterpart of `normalize_error`, for the sync `invoke`/`stream` API."""
    try:
        yield
    except ModelError:
        raise
    except (rate_limit_exc, connection_exc, status_exc, Exception) as e:
        raise _map_error(e, model, rate_limit_exc, connection_exc, status_exc) from e