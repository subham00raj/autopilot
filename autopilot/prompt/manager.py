from typing import Any, Literal, overload
from autopilot.middleware.tracing import langfuse

PromptType = Literal["chat", "text"]


class PromptManager:

    def __init__(
        self,
        cache_ttl_seconds: int = 2,
        max_retries: int | None = 3,
        fetch_timeout_seconds: int | None = None,
    ) -> None:
        self.cache_ttl_seconds = cache_ttl_seconds
        self.max_retries = max_retries
        self.fetch_timeout_seconds = fetch_timeout_seconds

    @staticmethod
    def create(
        name: str,
        prompt: str | list[dict[str, Any]],
        prompt_type: PromptType = "chat",
        labels: list[str] | None = None,
        tags: list[str] | None = None,
        config: dict[str, Any] | None = None,
        commit_message: str | None = None,
    ) -> Any:

        try:
            return langfuse.create_prompt(
                name=name,
                type=prompt_type,
                prompt=prompt,
                labels=labels or ["latest"],
                tags=tags,
                config=config,
                commit_message=commit_message,
            )

        except Exception as e:
            raise RuntimeError(
                f"Failed to create prompt '{name}' "
                f"in Langfuse: {e}"
            ) from e

    def fetch(
        self,
        name: str,
        prompt_type: PromptType = "chat",
        version: int | None = None,
        label: str | None = "latest",
        fallback: list[Any] | None = None,
    ) -> Any:

        try:
            return langfuse.get_prompt(
                name=name,
                type=prompt_type,
                label=label,
                version=version,
                fallback=fallback,
                max_retries=self.max_retries,
                fetch_timeout_seconds=self.fetch_timeout_seconds,
                cache_ttl_seconds=self.cache_ttl_seconds,
            )

        except Exception as e:
            raise RuntimeError(
                f"Failed to fetch prompt '{name}' "
                f"from Langfuse: {e}"
            ) from e

    @overload
    def assemble(
        self,
        name: str,
        variables: dict[str, Any] | None = None,
        prompt_type: Literal["chat"] = "chat",
        label: str = "latest",
    ) -> list:
        ...

    @overload
    def assemble(
        self,
        name: str,
        variables: dict[str, Any] | None = None,
        prompt_type: Literal["text"] = "text",
        label: str = "latest",
    ) -> str:
        ...

    def assemble(
        self,
        name: str,
        variables: dict[str, Any] | None = None,
        prompt_type: PromptType = "chat",
        label: str = "latest",
    ) -> list | str:

        prompt = self.fetch(
            name=name,
            prompt_type=prompt_type,
            label=label,
        )
        return prompt.compile(**(variables or {}))


    
if __name__ == "__main__":
    from pprint import pprint
    prompt_manager = PromptManager()
    prompt = prompt_manager.fetch("base-agent/step.md", prompt_type="text")
    pprint(prompt.prompt)