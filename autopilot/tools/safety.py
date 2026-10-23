"""Host-owned permission policy and log redaction. Model text never updates policy."""

import fnmatch
import json
import os
import re
from typing import Literal

from pydantic import BaseModel, Field, JsonValue

from autopilot.core.messages import ToolDefinition

PermissionMode = Literal["ask", "accept_edits", "auto", "read_only"]


class PermissionPolicy(BaseModel):
    mode: PermissionMode = "ask"
    allow: list[str] = Field(default_factory=list)
    deny: list[str] = Field(default_factory=list)

    def decide(
        self, tool: ToolDefinition, arguments: dict[str, JsonValue]
    ) -> Literal["allow", "deny", "ask"]:
        command = str(arguments.get("command", ""))
        path = str(arguments.get("path", "."))
        candidates = [f"{tool.name}({path})"]
        if tool.name in {"write_file", "edit_file"}:
            candidates.append(f"edit({path})")
        if tool.name == "bash":
            candidates = [f"bash({command})"]
        deny_targets = [*candidates, command] if tool.name == "bash" else candidates
        deny_rules = [
            rule[5:-1] if rule.startswith("deny(") and rule.endswith(")") else rule
            for rule in self.deny
        ]
        if any(fnmatch.fnmatchcase(c, rule) for rule in deny_rules for c in deny_targets):
            return "deny"
        if self.mode == "read_only":
            return "allow" if tool.is_read_only else "deny"
        if tool.is_read_only and not tool.requires_permission:
            return "allow"
        if self.mode == "accept_edits" and tool.name in {"write_file", "edit_file"}:
            return "allow"
        if self.mode == "auto":
            # Shell globs are not a shell parser. Never auto-approve compound syntax,
            # substitutions, redirects, newlines or escapes through a prefix rule.
            if tool.name == "bash" and re.search(r"[;&|`$<>\n\r\\(){}]", command):
                return "deny"
            return (
                "allow"
                if any(fnmatch.fnmatchcase(c, rule) for rule in self.allow for c in candidates)
                else "deny"
            )
        return "ask"


class Redactor:
    def __init__(self) -> None:
        self.secrets = sorted(
            {
                v
                for k, v in os.environ.items()
                if len(v) >= 6 and re.search(r"KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL", k, re.I)
            },
            key=len,
            reverse=True,
        )

    def text(self, text: str) -> str:
        for secret in self.secrets:
            text = text.replace(secret, "[REDACTED]")
        return re.sub(
            r"(?i)((?:api[_-]?key|password|secret|authorization|access[_-]?token)\s*[=:]\s*)[^\s,;]+",
            r"\1[REDACTED]",
            text,
        )

    def value(self, value: JsonValue) -> JsonValue:
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, list):
            return [self.value(v) for v in value]
        if isinstance(value, dict):
            return {
                k: "[REDACTED]"
                if re.fullmatch(
                    r"api[_-]?key|access[_-]?token|secret|password|authorization", k, re.I
                )
                else self.value(v)
                for k, v in value.items()
            }
        return value


def injection_warning(text: str) -> bool:
    return bool(
        re.search(
            r"ignore (?:all |previous |prior )*instructions|system prompt|delete (?:all |the )?files|you are now",
            text,
            re.I,
        )
    )


def safe_json(value: JsonValue, redactor: Redactor) -> str:
    return json.dumps(redactor.value(value), ensure_ascii=False)
