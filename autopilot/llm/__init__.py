from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from llm.openai.chat import ChatOpenAI
    from llm.anthropic.chat import ChatAnthropic
    from llm.nvidia.chat import ChatNVIDIA
    from llm.gemini.chat import ChatGemini

__all__ = [
    "ChatOpenAI",
    "ChatAnthropic",
    "ChatNVIDIA",
    "ChatGemini",
]

_LAZY_IMPORTS = {
    "ChatOpenAI": "llm.openai.chat",
    "ChatAnthropic": "llm.anthropic.chat",
    "ChatNVIDIA": "llm.nvidia.chat",
    "ChatGemini": "llm.gemini.chat",
}


def __getattr__(name: str):
    module_path = _LAZY_IMPORTS.get(name)
    if module_path is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    import importlib
    module = importlib.import_module(module_path)
    return getattr(module, name)