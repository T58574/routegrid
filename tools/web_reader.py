import asyncio
import logging

import trafilatura

logger = logging.getLogger(__name__)

MAX_CONTENT_LENGTH = 4000
FETCH_TIMEOUT = 15


async def fetch_webpage(url: str) -> str:
    """Fetch a webpage and extract clean text content."""

    def _work() -> str:
        downloaded = trafilatura.fetch_url(url)
        if not downloaded:
            return f"Failed to load page: {url}"

        text = trafilatura.extract(downloaded)
        if not text:
            return f"Failed to extract text from page: {url}"

        if len(text) > MAX_CONTENT_LENGTH:
            text = text[:MAX_CONTENT_LENGTH] + "\n\n... (truncated)"

        return text

    try:
        return await asyncio.wait_for(
            asyncio.to_thread(_work),
            timeout=FETCH_TIMEOUT,
        )
    except asyncio.TimeoutError:
        return f"Page load timeout ({FETCH_TIMEOUT}s): {url}"
    except Exception as e:
        return f"Page load error: {e}"


def get_tool_definitions() -> list[dict]:
    """Return tool definitions for registration."""
    return [
        {
            "name": "fetch_webpage",
            "description": (
                "Fetch a webpage URL and extract its main text content. "
                "Returns clean text without HTML tags, limited to 4000 characters. "
                "Use this to read articles, documentation, or any web page content."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "Full URL of the webpage to fetch (e.g. 'https://example.com/article')",
                    },
                },
                "required": ["url"],
            },
            "func": fetch_webpage,
        },
    ]
