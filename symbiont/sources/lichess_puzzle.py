import logging

import httpx

from symbiont.feeds import ContentFeed, ContentItem

logger = logging.getLogger(__name__)

_API_URL = "https://lichess.org/api/puzzle/daily"


class LichessPuzzleFeed(ContentFeed):
    name = "lichess_puzzle"
    default_interval = 1440  # 24 hours

    async def fetch(self) -> list[ContentItem]:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(_API_URL, headers={"Accept": "application/json"})
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:
            logger.warning(f"LichessPuzzleFeed fetch failed: {e}")
            return []

        puzzle = data.get("puzzle", {})
        puzzle_id = puzzle.get("id", "unknown")
        rating = puzzle.get("rating", "?")
        themes = puzzle.get("themes", [])
        themes_str = ", ".join(themes[:3]) if themes else "none"

        return [ContentItem(
            id=puzzle_id,
            title="Chess Puzzle of the Day",
            body=f"Rating: {rating}, Themes: {themes_str}",
            url=f"https://lichess.org/training/{puzzle_id}",
            source="lichess_puzzle",
        )]
