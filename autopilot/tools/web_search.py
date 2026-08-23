import httpx

import settings
from autopilot.tools.base import tool

TAVILY_SEARCH_URL = "https://api.tavily.com/search"


@tool
async def web_search(query: str, max_results: int = 5) -> str:
    """
    Search the web via Tavily and return the top results as title/url/snippet.

    Args:
        query: what to search for.
        max_results: how many results to return.
    """
    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.post(
            TAVILY_SEARCH_URL,
            json={
                "api_key": settings.tavily_api_key,
                "query": query,
                "max_results": max_results,
            },
        )
        response.raise_for_status()
        data = response.json()

    results = data.get("results", [])
    if not results:
        return "No results found."

    lines = []
    for result in results:
        lines.append(f"- {result.get('title', '')} ({result.get('url', '')}): {result.get('content', '')}")
    return "\n".join(lines)
