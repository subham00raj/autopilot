from typing import Any
from llm.trace import langfuse


class PromptManager:
    """
    PromptManager handles fetching and creating prompts both from local memory
    and from Langfuse prompt management.
    """

    def __init__(self):
        self.prompts = {}

    def fetch_prompt(self, name: str, type: str = "chat") -> Any:
        """Fetch a prompt from Langfuse by name."""
        prompt = langfuse.get_prompt(name, type=type)
        return prompt


if __name__ == "__main__":
    prompt_manager = PromptManager()
    prompt = prompt_manager.fetch_prompt("base-agent/planner.md", type="chat")
    print("=== Fetched Prompt ===")
    print(prompt.prompt)