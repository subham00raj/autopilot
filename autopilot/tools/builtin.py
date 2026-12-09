"""Tools every agent gets by default: a safe calculator and Tavily web search.

They live in their own registry, so importing this module does not add them to
the shared default registry; ``Agent`` adds them unless ``builtin_tools=False``.
"""

from __future__ import annotations

import ast
import math
import operator
import os
from collections.abc import Callable
from typing import Any, Literal, cast

import httpx

import autopilot.config  # noqa: F401  (loads .env so TAVILY_API_KEY is visible)
from autopilot.tools.base import tool
from autopilot.tools.registry import ToolRegistry

_BUILTINS = ToolRegistry(isolated=True)

# ----------------------------------------------------------------- calculator

_BIN_OPS: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS: dict[type[ast.unaryop], Callable[[Any], Any]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
_FUNCTIONS: dict[str, Callable[..., Any]] = {
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "sqrt": math.sqrt,
    "cbrt": math.cbrt,
    "exp": math.exp,
    "log": math.log,
    "log2": math.log2,
    "log10": math.log10,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "atan2": math.atan2,
    "sinh": math.sinh,
    "cosh": math.cosh,
    "tanh": math.tanh,
    "degrees": math.degrees,
    "radians": math.radians,
    "floor": math.floor,
    "ceil": math.ceil,
    "factorial": math.factorial,
    "gcd": math.gcd,
    "lcm": math.lcm,
    "comb": math.comb,
    "perm": math.perm,
    "hypot": math.hypot,
}
_CONSTANTS: dict[str, float] = {"pi": math.pi, "e": math.e, "tau": math.tau, "inf": math.inf}

_MAX_EXPONENT = 10_000  # stops 9**9**9-style expressions from hanging the process
_MAX_FACTORIAL = 10_000
_MAX_RESULT_BITS = 100_000
_MAX_EXPRESSION_CHARS = 1_000


def _eval_node(node: ast.AST) -> Any:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ValueError(f"unsupported literal: {node.value!r}")
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left, right = _eval_node(node.left), _eval_node(node.right)
        if isinstance(node.op, ast.Pow):
            if abs(right) > _MAX_EXPONENT:
                raise ValueError(f"exponent too large (limit {_MAX_EXPONENT})")
            if isinstance(left, int) and abs(left).bit_length() * abs(right) > _MAX_RESULT_BITS:
                raise ValueError("result too large")
        return _BIN_OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _UNARY_OPS[type(node.op)](_eval_node(node.operand))
    if isinstance(node, ast.Name):
        if node.id in _CONSTANTS:
            return _CONSTANTS[node.id]
        raise ValueError(f"unknown name: {node.id}")
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
        func = _FUNCTIONS.get(node.func.id)
        if func is None:
            raise ValueError(f"unknown function: {node.func.id}")
        args = [_eval_node(arg) for arg in node.args]
        if func is math.factorial and args and args[0] > _MAX_FACTORIAL:
            raise ValueError(f"factorial argument too large (limit {_MAX_FACTORIAL})")
        return func(*args)
    raise ValueError(f"unsupported expression: {ast.dump(node)[:80]}")


def evaluate(expression: str) -> int | float:
    """Evaluate an arithmetic expression without ``eval``."""
    if len(expression) > _MAX_EXPRESSION_CHARS:
        raise ValueError(f"expression longer than {_MAX_EXPRESSION_CHARS} characters")
    try:
        tree = ast.parse(expression.replace("^", "**"), mode="eval")
    except SyntaxError as error:
        raise ValueError(f"invalid expression: {error.msg}") from error
    result = _eval_node(tree)
    if isinstance(result, float) and result.is_integer() and abs(result) < 2**53:
        return int(result)
    return cast(int | float, result)


@tool(registry=_BUILTINS, is_read_only=True, requires_permission=False)
def calculator(expression: str) -> str:
    """Evaluate a math expression exactly and return the result. Use this for any
    arithmetic instead of computing in your head.

    Supports + - * / // % and ** (or ^), parentheses, the constants pi, e, tau, inf,
    and the functions abs, round, min, max, sqrt, cbrt, exp, log (natural, or
    log(x, base)), log2, log10, sin, cos, tan, asin, acos, atan, atan2, sinh, cosh,
    tanh, degrees, radians, floor, ceil, factorial, gcd, lcm, comb, perm, hypot.
    Trig functions use radians. Example: "sqrt(2) * (3 + 4)^2 / log10(1000)".
    """
    try:
        return str(evaluate(expression))
    except (ValueError, ArithmeticError, TypeError) as error:
        return f"Error: {error}"


# ----------------------------------------------------------------- web search

TAVILY_SEARCH_URL = "https://api.tavily.com/search"


class TavilyError(RuntimeError):
    """Tavily returned an error or could not be reached."""


async def tavily_search(
    query: str,
    *,
    api_key: str,
    max_results: int = 5,
    topic: Literal["general", "news", "finance"] = "general",
    search_depth: Literal["basic", "advanced"] = "basic",
    include_answer: bool = True,
    timeout: float = 30.0,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """POST one search request to Tavily and return its JSON response."""
    payload = {
        "query": query,
        "max_results": max_results,
        "topic": topic,
        "search_depth": search_depth,
        "include_answer": include_answer,
    }
    headers = {"Authorization": f"Bearer {api_key}"}
    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=timeout)
    try:
        response = await http.post(TAVILY_SEARCH_URL, json=payload, headers=headers)
    except httpx.HTTPError as error:
        raise TavilyError(f"Tavily request failed: {error}") from error
    finally:
        if owns_client:
            await http.aclose()

    if response.status_code != 200:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        raise TavilyError(f"Tavily returned HTTP {response.status_code}: {detail}")
    data: dict[str, Any] = response.json()
    return data


@tool(registry=_BUILTINS, is_read_only=True, requires_permission=False)
async def web_search(
    query: str,
    max_results: int,
    topic: Literal["general", "news", "finance"],
) -> str:
    """Search the web for current information and return a short answer plus the
    top results (title, URL, snippet). Use it for recent events, facts you are
    unsure of, prices, documentation, or anything after your training data.
    Cite the URLs you rely on.

    Args (all required): query is a focused search query; max_results is 1-10
    (5 is a good default); topic is "general", "news" for recent events, or
    "finance".
    """
    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        return "Error: web search is not configured (TAVILY_API_KEY is not set)."
    data = await tavily_search(
        query, api_key=api_key, max_results=max(1, min(max_results, 10)), topic=topic
    )

    lines: list[str] = []
    if data.get("answer"):
        lines.append(f"Answer: {data['answer']}\n")
    results = data.get("results") or []
    for index, item in enumerate(results, 1):
        lines.append(f"[{index}] {item.get('title') or 'Untitled'}\n{item.get('url', '')}")
        if item.get("content"):
            lines.append(item["content"].strip())
        lines.append("")
    if not results:
        lines.append("No results found.")
    return "\n".join(lines).strip()


# --------------------------------------------------------------------- public


def builtin_tools() -> list[Callable[..., Any]]:
    """The default tools that are usable right now.

    ``web_search`` is left out when ``TAVILY_API_KEY`` is not set, so the model
    is never offered a tool that can only fail.
    """
    tools: list[Callable[..., Any]] = [calculator]
    if os.getenv("TAVILY_API_KEY"):
        tools.append(web_search)
    return tools


def register_builtins(registry: ToolRegistry) -> list[str]:
    """Register the available built-in tools in ``registry``; return their names.

    A tool whose name is already taken by a different callable is left alone, so
    a user-defined ``calculator`` or ``web_search`` wins.
    """
    added: list[str] = []
    for func in builtin_tools():
        name = func._tool_meta["name"]  # type: ignore[attr-defined]
        if registry.has(name) and registry.get(name) is not func:
            continue
        registry.register(func)
        added.append(name)
    return added
