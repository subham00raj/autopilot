"""OpenAI SDK adapter, imported lazily."""

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from autopilot.llm.openai.chat import ChatOpenAI

__all__ = ["ChatOpenAI"]


def __getattr__(name: str) -> Any:
    if name != "ChatOpenAI":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    from autopilot.llm.openai.chat import ChatOpenAI

    return ChatOpenAI
