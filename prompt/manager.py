from typing import Any
from llm.trace import langfuse


class PromptManager:
    """
    PromptManager handles fetching and creating prompts both from local memory
    and from Langfuse prompt management.
    """

    def __init__(self):
        self.prompts = {}

    @staticmethod
    def fetch(name: str, type: str = "chat") -> Any:
        """Fetch a prompt from Langfuse by name."""
        try:
            prompt = langfuse.get_prompt(name, type=type)
        except Exception as e:
            raise RuntimeError(f"Failed to fetch prompt '{name}' from Langfuse: {e}")
        return prompt

    def compile(self, name: str, type: str = "chat", **kwargs) -> Any:
        """Fetch and compile a prompt with provided variables."""
        prompt = self.fetch(name, type=type)
        if kwargs:
            compiled_prompt = prompt.compile(**kwargs)
            return compiled_prompt
        return prompt