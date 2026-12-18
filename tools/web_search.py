"""Web search tool using DuckDuckGo/SearXNG."""

import asyncio
import logging
from ddgs import DDGS

logger = logging.getLogger(__name__)


async def web_search(query: str, max_results: int = 5) -> str:
    """Search the web using DuckDuckGo and return results."""
    max_results = int(max_results)
    query = query[:500].strip()
    if not query:
        return "Search query is empty."
    try:
        results = await asyncio.to_thread(DDGS().text, query, max_results=max_results)
        if not results:
            return "No results found."
        lines = []
        for r in results:
            lines.append(f"**{r['title']}**\n{r['body']}\nURL: {r['href']}\n")
        return "\n".join(lines)
    except Exception as e:
        logger.error(f"Web search failed: {e}")
        return f"Search failed: {e}"


def get_tool_definitions() -> list[dict]:
    return [
        {
            "name": "web_search",
            "description": "Search the web using DuckDuckGo. Returns titles, snippets, and URLs.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"},
                    "max_results": {"type": "integer", "description": "Max results to return (default 5)"},
                },
                "required": ["query"],
            },
            "func": web_search,
        },
    ]
