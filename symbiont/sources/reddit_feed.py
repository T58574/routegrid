import logging

import httpx

from symbiont.feeds import ContentFeed, ContentItem
from config import settings

logger = logging.getLogger(__name__)

_HEADERS = {"User-Agent": "NEXUS/1.0"}


class RedditFeed(ContentFeed):
    name = "reddit"
    default_interval = 240  # 4 hours

    async def fetch(self) -> list[ContentItem]:
        subreddits = [s.strip() for s in settings.reddit_subreddits.split(",") if s.strip()]
        items: list[ContentItem] = []

        async with httpx.AsyncClient(timeout=10, headers=_HEADERS) as client:
            for sub in subreddits:
                if len(items) >= 10:
                    break
                try:
                    resp = await client.get(
                        f"https://www.reddit.com/r/{sub}/hot.json?limit=5"
                    )
                    resp.raise_for_status()
                    data = resp.json()
                except Exception as e:
                    logger.warning(f"RedditFeed fetch failed for r/{sub}: {e}")
                    continue

                posts = data.get("data", {}).get("children", [])
                count = 0
                for post in posts:
                    if count >= 3:
                        break
                    p = post.get("data", {})
                    score = p.get("score", 0)
                    if score < 10:
                        continue
                    post_id = p.get("id", "")
                    if not post_id:
                        continue
                    num_comments = p.get("num_comments", 0)
                    permalink = f"https://www.reddit.com{p.get('permalink', '')}"
                    items.append(ContentItem(
                        id=f"t3_{post_id}",
                        title=p.get("title", "Reddit post"),
                        body=f"r/{sub} | +{score} | {num_comments} comments",
                        url=permalink,
                        source="reddit",
                    ))
                    count += 1

        return items[:10]
