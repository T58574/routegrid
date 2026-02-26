import logging

import httpx

from symbiont.feeds import ContentFeed, ContentItem
from config import settings

logger = logging.getLogger(__name__)

_API_URL = "https://api.nasa.gov/planetary/apod"


class NasaApodFeed(ContentFeed):
    name = "nasa_apod"
    default_interval = 1440  # 24 hours

    async def fetch(self) -> list[ContentItem]:
        if not settings.nasa_api_key:
            logger.warning("NASA API key not configured, skipping APOD fetch")
            return []

        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(_API_URL, params={"api_key": settings.nasa_api_key})
                resp.raise_for_status()
                data = resp.json()
        except Exception as e:
            logger.warning(f"NasaApodFeed fetch failed: {e}")
            return []

        date = data.get("date", "unknown")
        title = data.get("title", "NASA APOD")
        explanation = data.get("explanation", "")
        if len(explanation) > 300:
            explanation = explanation[:297] + "..."

        return [ContentItem(
            id=date,
            title=f"NASA APOD: {title}",
            body=explanation,
            url=data.get("hdurl") or data.get("url"),
            image_url=data.get("url"),
            source="nasa_apod",
        )]
