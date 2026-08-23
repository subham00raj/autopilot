from typing import TYPE_CHECKING

from autopilot.llm.base import BaseChatModel, ChatResponse, Message, ToolCall

if TYPE_CHECKING:
    from autopilot.llm.openai.chat import ChatOpenAI
    from autopilot.llm.anthropic.chat import ChatAnthropic
    from autopilot.llm.nvidia.chat import ChatNVIDIA
    from autopilot.llm.gemini.chat import ChatGemini

__all__ = [
    "ChatOpenAI",
    "ChatAnthropic",
    "ChatNVIDIA",
    "ChatGemini",
    "BaseChatModel",
    "ChatResponse",
    "Message",
    "ToolCall",
]

_LAZY_IMPORTS = {
    "ChatOpenAI": "autopilot.llm.openai.chat",
    "ChatAnthropic": "autopilot.llm.anthropic.chat",
    "ChatNVIDIA": "autopilot.llm.nvidia.chat",
    "ChatGemini": "autopilot.llm.gemini.chat",
}


def __getattr__(name: str):
    module_path = _LAZY_IMPORTS.get(name)
    if module_path is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    import importlib
    module = importlib.import_module(module_path)
    return getattr(module, name)