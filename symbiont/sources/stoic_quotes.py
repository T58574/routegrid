import hashlib
import logging
import random

import httpx

from symbiont.feeds import ContentFeed, ContentItem

logger = logging.getLogger(__name__)

_API_URL = "https://stoic-quotes.com/api/quote"

FALLBACK_QUOTES = [
    ("Marcus Aurelius", "You have power over your mind, not outside events. Realize this, and you will find strength."),
    ("Marcus Aurelius", "The impediment to action advances action. What stands in the way becomes the way."),
    ("Epictetus", "It is not what happens to you, but how you react to it that matters."),
    ("Epictetus", "Make the best use of what is in your power, and take the rest as it happens."),
    ("Seneca", "Luck is what happens when preparation meets opportunity."),
    ("Seneca", "We suffer more in imagination than in reality."),
    ("Marcus Aurelius", "Very little is needed to make a happy life; it is all within yourself, in your way of thinking."),
    ("Epictetus", "Wealth consists not in having great possessions, but in having few wants."),
    ("Marcus Aurelius", "Accept the things to which fate binds you, and love the people with whom fate brings you together."),
    ("Seneca", "Begin at once to live, and count each separate day as a separate life."),
]


class StoicQuoteFeed(ContentFeed):
    name = "stoic_quote"
    default_interval = 1440  # 24 hours

    async def fetch(self) -> list[ContentItem]:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.get(_API_URL)
                resp.raise_for_status()
                data = resp.json()
            text = data.get("text", "")
            author = data.get("author", "Unknown")
        except Exception as e:
            logger.warning(f"StoicQuoteFeed fetch failed, using fallback: {e}")
            author, text = random.choice(FALLBACK_QUOTES)

        if not text:
            author, text = random.choice(FALLBACK_QUOTES)

        from datetime import date
        day_str = date.today().isoformat()
        item_id = hashlib.md5(f"{day_str}:{text}".encode()).hexdigest()[:16]

        return [ContentItem(
            id=item_id,
            title=author,
            body=text,
            source="stoic_quote",
        )]
