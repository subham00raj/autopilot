"""Deferred tool loading.

Tools marked ``defer_loading=True`` are not sent to the model up front. The
agent offers one ``search_tools`` tool instead; the tools a search returns are
sent on the following steps of the same run. This keeps large tool sets (an MCP
server with hundreds of tools) out of every request.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

SEARCH_TOOL_NAME = "search_tools"
DEFAULT_RESULTS = 8
MAX_RESULTS = 20

_WORD = re.compile(r"[a-z0-9]+")


def _words(text: str) -> list[str]:
    # Split snake_case and camelCase names into words too.
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text).replace("_", " ")
    return _WORD.findall(spaced.lower())


def _stem(word: str) -> str:
    """Crude plural folding so 'surveys' matches 'survey'."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def search_tools_spec(deferred: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The ``search_tools`` function spec, describing what is hidden."""
    groups = Counter(name.split("__", 1)[0] for name in deferred if "__" in name)
    where = (
        " Groups: " + ", ".join(f"{group} ({count})" for group, count in groups.most_common()) + "."
        if groups
        else ""
    )
    return {
        "type": "function",
        "name": SEARCH_TOOL_NAME,
        "description": (
            f"Find and load more tools. {len(deferred)} tools are available but not yet "
            f"loaded.{where} Search with a few keywords describing the action and the "
            "object (e.g. 'list surveys', 'create collector schedule'), or load tools by "
            "exact name with 'select:name1,name2'. Matching tools become callable right "
            "after this call. Search before saying a capability is unavailable."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Keywords, or 'select:' followed by comma-separated tool names.",
                },
                "max_results": {
                    "type": "integer",
                    "description": f"How many tools to load (1-{MAX_RESULTS}); {DEFAULT_RESULTS} is a good default.",
                },
            },
            "required": ["query", "max_results"],
            "additionalProperties": False,
        },
        "strict": True,
        "defer_loading": False,
    }


def find_tools(
    deferred: dict[str, dict[str, Any]], query: str, max_results: int = DEFAULT_RESULTS
) -> list[str]:
    """Names of the deferred tools that best match ``query``, best first."""
    limit = max(1, min(int(max_results), MAX_RESULTS))
    query = query.strip()

    if query.lower().startswith("select:"):
        wanted = [name.strip() for name in query[len("select:") :].split(",")]
        return [name for name in wanted if name in deferred][:MAX_RESULTS]

    terms = {_stem(w) for w in _words(query)}
    if not terms:
        return []
    scored: list[tuple[float, str]] = []
    for name, spec in deferred.items():
        if name == query:
            scored.append((1e9, name))
            continue
        name_words = {_stem(w) for w in _words(name.split("__", 1)[-1])}
        desc_words = {_stem(w) for w in _words(spec.get("description") or "")}
        hits_name = len(terms & name_words)
        hits_desc = len(terms & desc_words)
        if not hits_name and not hits_desc:
            continue
        # Name matches count most; reward covering every term; prefer short names.
        score = 3 * hits_name + hits_desc + (2 if terms <= name_words | desc_words else 0)
        score -= 0.01 * len(name_words)
        scored.append((score, name))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [name for _, name in scored[:limit]]


def describe_found(deferred: dict[str, dict[str, Any]], names: list[str]) -> str:
    if not names:
        return (
            "No matching tools. Try different keywords (synonyms, the object's name), "
            "or a broader query."
        )
    lines = [f"Loaded {len(names)} tool(s); call them directly now:"]
    for name in names:
        description = " ".join((deferred[name].get("description") or "").split())
        if len(description) > 160:
            description = description[:159] + "…"
        lines.append(f"- {name}: {description}")
    return "\n".join(lines)
