import asyncio
import hashlib
import logging

import feedparser

from symbiont.feeds import ContentFeed, ContentItem

logger = logging.getLogger(__name__)


class RSSFeed(ContentFeed):
    default_interval = 360  # 6 hours default

    def __init__(self, name: str, url: str, interval: int = 360, max_items: int = 5):
        self.name = name
        self._url = url
        self.default_interval = interval
        self._max_items = max_items

    async def fetch(self) -> list[ContentItem]:
        try:
            parsed = await asyncio.to_thread(feedparser.parse, self._url)
        except Exception as e:
            logger.warning(f"RSSFeed '{self.name}' parse failed: {e}")
            return []

        items = []
        for entry in parsed.entries[: self._max_items]:
            entry_id = getattr(entry, "id", None) or getattr(entry, "link", "")
            if not entry_id:
                continue
            item_id = hashlib.md5(entry_id.encode()).hexdigest()[:16]
            title = getattr(entry, "title", "RSS entry")
            summary = getattr(entry, "summary", "") or ""
            if len(summary) > 200:
                summary = summary[:197] + "..."
            url = getattr(entry, "link", None)
            items.append(ContentItem(
                id=f"{self.name}_{item_id}",
                title=title,
                body=summary,
                url=url,
                source=self.name,
            ))
        return items


RSS_FEEDS: list[RSSFeed] = [
    RSSFeed("google_news", "https://news.google.com/rss?hl=ru&gl=RU&ceid=RU:ru", interval=120, max_items=5),
    RSSFeed("naked_science", "https://naked-science.ru/feed", interval=360, max_items=3),
    RSSFeed("arxiv_ai", "https://export.arxiv.org/rss/cs.AI", interval=720, max_items=3),
    RSSFeed("arxiv_cl", "https://export.arxiv.org/rss/cs.CL", interval=720, max_items=3),
    RSSFeed("e1_ekb", "https://www.e1.ru/news/rss/", interval=240, max_items=3),
]
