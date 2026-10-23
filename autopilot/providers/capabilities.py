"""Conservative model capabilities; explicit configuration overrides guesses."""

from pydantic import BaseModel, Field


class Capabilities(BaseModel):
    context_window: int = Field(default=8192, gt=0)
    tools: bool = False
    vision: bool = False
    thinking: bool = False


class CapabilityRegistry:
    def __init__(self) -> None:
        self._models: dict[tuple[str, str], Capabilities] = {}

    def register(self, provider: str, model: str, capabilities: Capabilities) -> None:
        self._models[provider, model] = capabilities

    def get(self, provider: str, model: str) -> Capabilities:
        return self._models.get((provider, model), Capabilities())


def count_tokens(text: str) -> int:
    """Use an installed tokenizer when available, otherwise a conservative byte estimate."""
    try:
        import tiktoken

        encoding = tiktoken.get_encoding("cl100k_base")
        return len(encoding.encode(text, disallowed_special=()))
    except ImportError, OSError, ValueError:
        return max(1, (len(text.encode("utf-8")) + 2) // 3) if text else 0
