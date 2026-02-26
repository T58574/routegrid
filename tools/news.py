import asyncio
import logging
from urllib.parse import quote

import feedparser

logger = logging.getLogger(__name__)


async def get_news(query: str = "", count: int = 5) -> str:
    """Get latest news from Google News RSS."""
    count = max(1, min(10, count))

    def _work() -> str:
        if query:
            url = f"https://news.google.com/rss/search?q={quote(query)}&hl=ru&gl=RU&ceid=RU:ru"
        else:
            url = "https://news.google.com/rss?hl=ru&gl=RU&ceid=RU:ru"

        feed = feedparser.parse(url)

        if not feed.entries:
            if query:
                return f"No news found for query '{query}'"
            return "Failed to load news"

        entries = feed.entries[:count]
        lines = []
        header = f"News for '{query}'" if query else "Top headlines"
        lines.append(f"{header} ({len(entries)}):")

        for i, entry in enumerate(entries, 1):
            title = entry.get("title", "No title")
            source = entry.get("source", {}).get("title", "")
            published = entry.get("published", "")
            # Shorten date to just date part
            if published and "," in published:
                published = published.split(",")[1].strip().rsplit(" ", 2)[0]

            source_str = f" — {source}" if source else ""
            date_str = f" ({published})" if published else ""
            lines.append(f"  {i}. {title}{source_str}{date_str}")

        return "\n".join(lines)

    return await asyncio.to_thread(_work)


def get_tool_definitions() -> list[dict]:
    """Return tool definitions for registration."""
    return [
        {
            "name": "get_news",
            "description": (
                "Get latest news headlines from Google News. "
                "With a query — search news on a topic. Without a query — top headlines. "
                "Returns title, source, and date for each article. "
                "Use fetch_webpage to read full article content."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search query for news (empty for top headlines)",
                    },
                    "count": {
                        "type": "integer",
                        "description": "Number of articles to return (1-10)",
                    },
                },
                "required": [],
            },
            "func": get_news,
        },
    ]
