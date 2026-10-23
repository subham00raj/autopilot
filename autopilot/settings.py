import os
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


class Config(BaseModel):
    provider: Literal["ollama", "openai", "anthropic"] = "ollama"
    model: str = "llama3.2"
    base_url: str | None = None
    api_key_env: str | None = None
    database: Path = Field(default_factory=lambda: Path.home() / ".autopilot" / "history.sqlite3")
    native_tools: bool = False
    context_window: int = Field(default=8192, gt=0)
    max_tokens: int = Field(default=2048, gt=0)
    temperature: float = Field(default=0.7, ge=0, le=2)

    @property
    def endpoint(self) -> str:
        return (
            self.base_url
            or {
                "ollama": "http://127.0.0.1:11434",
                "openai": "http://127.0.0.1:1234/v1",
                "anthropic": "https://api.anthropic.com/v1",
            }[self.provider]
        )

    @property
    def api_key(self) -> str | None:
        name = (
            self.api_key_env
            or {
                "ollama": "OLLAMA_API_KEY",
                "openai": "OPENAI_API_KEY",
                "anthropic": "ANTHROPIC_API_KEY",
            }[self.provider]
        )
        return os.environ.get(name)


def load_config(workspace: Path | None = None, **overrides: object) -> Config:
    values: dict[str, object] = {}
    for path in (
        Path.home() / ".autopilot/config.toml",
        (workspace or Path.cwd()) / ".harness/config.toml",
    ):
        if path.is_file():
            with path.open("rb") as file:
                values.update(tomllib.load(file).get("harness", {}))
    for name in Config.model_fields:
        if (value := os.environ.get(f"AUTOPILOT_{name.upper()}")) is not None:
            values[name] = value
    values.update({key: value for key, value in overrides.items() if value is not None})
    return Config.model_validate(values)
