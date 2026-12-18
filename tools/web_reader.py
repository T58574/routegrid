"""Web page reader — fetch and extract text content from URLs."""

import asyncio
import logging

import httpx
import trafilatura

logger = logging.getLogger(__name__)

MAX_CONTENT_LENGTH = 4000
FETCH_TIMEOUT = 15
_JINA_READER_PREFIX = "https://r.jina.ai/"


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


async def fetch_webpage_jina(url: str) -> str:
    """Fetch a webpage via Jina Reader (r.jina.ai) and return extracted text."""
    url = (url or "").strip()
    if not url:
        return "Failed to load page: "

    # Accept either a normal URL or a direct r.jina.ai URL.
    if url.startswith(_JINA_READER_PREFIX):
        jina_url = url
    else:
        if not (url.startswith("http://") or url.startswith("https://")):
            return f"Failed to load page: {url}"
        jina_url = f"{_JINA_READER_PREFIX}{url}"

    try:
        async with httpx.AsyncClient(timeout=FETCH_TIMEOUT) as client:
            resp = await client.get(
                jina_url,
                headers={"Accept": "text/plain; charset=utf-8"},
            )
            resp.raise_for_status()
            text = resp.text or ""
    except httpx.TimeoutException:
        return f"Page load timeout ({FETCH_TIMEOUT}s): {url}"
    except Exception as e:
        return f"Page load error: {e}"

    if not text.strip():
        return f"Failed to extract text from page: {url}"

    if len(text) > MAX_CONTENT_LENGTH:
        text = text[:MAX_CONTENT_LENGTH] + "\n\n... (truncated)"

    return text


def get_tool_definitions() -> list[dict]:
    """Return tool definitions for registration."""
    return [
        {
            "name": "fetch_webpage",
            "description": (
                "Fetch a webpage URL and extract its main text content using a local parser. "
                "Returns clean text without HTML tags, limited to 4000 characters. "
                "Fallback option — prefer fetch_webpage_jina for better quality extraction."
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
        {
            "name": "fetch_webpage_jina",
            "description": (
                "PREFERRED tool for reading web pages. Fetches URL via Jina Reader and returns clean text. "
                "Handles JS-rendered pages, paywalls, and complex layouts better than local parser. "
                "Always use this instead of fetch_webpage unless it fails. Returns up to 4000 characters."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": (
                            "Full URL of the webpage to fetch (e.g. 'https://example.com/article'). "
                            "You may also pass a direct 'https://r.jina.ai/https://...' URL."
                        ),
                    },
                },
                "required": ["url"],
            },
            "func": fetch_webpage_jina,
        },
    ]
