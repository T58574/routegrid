import logging

import httpx

from symbiont.feeds import ContentFeed, ContentItem
from config import settings

logger = logging.getLogger(__name__)

_API_URL = "https://hn.algolia.com/api/v1/search"


class HackerNewsFeed(ContentFeed):
    name = "hacker_news"
    default_interval = 120  # 2 hours

    async def fetch(self) -> list[ContentItem]:
        keywords = [k.strip() for k in settings.hn_keywords.split(",") if k.strip()]
        seen_ids: set[str] = set()
        all_hits: list[dict] = []

        async with httpx.AsyncClient(timeout=10) as client:
            for keyword in keywords:
                try:
                    resp = await client.get(
                        _API_URL,
                        params={
                            "query": keyword,
                            "tags": "story",
                            "numericFilters": "points>50",
                        },
                    )
                    resp.raise_for_status()
                    data = resp.json()
                except Exception as e:
                    logger.warning(f"HackerNewsFeed fetch failed for '{keyword}': {e}")
                    continue

                for hit in data.get("hits", []):
                    oid = hit.get("objectID", "")
                    if oid and oid not in seen_ids:
                        seen_ids.add(oid)
                        all_hits.append(hit)

        all_hits.sort(key=lambda h: h.get("points", 0), reverse=True)

        items = []
        for hit in all_hits[:5]:
            oid = hit.get("objectID", "")
            title = hit.get("title", "HN story")
            points = hit.get("points", 0)
            num_comments = hit.get("num_comments", 0)
            url = hit.get("url") or f"https://news.ycombinator.com/item?id={oid}"
            items.append(ContentItem(
                id=oid,
                title=title,
                body=f"+{points} | {num_comments} comments",
                url=url,
                source="hacker_news",
            ))
        return items
