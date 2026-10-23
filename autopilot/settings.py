import json
import os
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from autopilot.tools.safety import PermissionMode


class Config(BaseModel):
    provider: Literal["ollama", "openai", "anthropic"] = "ollama"
    model: str = "llama3.2"
    base_url: str | None = None
    api_key_env: str | None = None
    database: Path = Field(default_factory=lambda: Path.home() / ".autopilot" / "history.sqlite3")
    workspace: Path = Field(default_factory=Path.cwd)
    permission_mode: PermissionMode = "ask"
    allow: list[str] = Field(default_factory=list)
    deny: list[str] = Field(default_factory=list)
    audit_path: Path = Field(default_factory=lambda: Path.home() / ".autopilot/audit.jsonl")
    max_iterations: int = Field(default=10, ge=1, le=100)
    tool_timeout: float = Field(default=30, gt=0, le=3600)
    tool_output_limit: int = Field(default=16000, ge=256, le=1_000_000)
    tool_memory_mb: int = Field(default=512, ge=64)
    env_allowlist: list[str] = Field(default_factory=lambda: ["PATH", "LANG", "LC_ALL", "TERM"])
    token_budget: int | None = Field(default=None, gt=0)
    cost_budget_usd: float | None = Field(default=None, gt=0)
    input_cost_per_million: float | None = Field(default=None, ge=0)
    output_cost_per_million: float | None = Field(default=None, ge=0)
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
            values[name] = (
                json.loads(value) if name in {"allow", "deny", "env_allowlist"} else value
            )
    if workspace is not None:
        values["workspace"] = workspace
    values.update({key: value for key, value in overrides.items() if value is not None})
    return Config.model_validate(values)
