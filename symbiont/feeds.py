import json
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

import aiosqlite

logger = logging.getLogger(__name__)


@dataclass
class ContentItem:
    id: str
    title: str
    body: str
    url: Optional[str] = None
    image_url: Optional[str] = None
    source: str = ""
    tags: list[str] = field(default_factory=list)


class ContentFeed(ABC):
    name: str
    default_interval: int  # minutes

    @abstractmethod
    async def fetch(self) -> list[ContentItem]:
        ...

    def get_default_config(self) -> dict:
        return {"enabled": True, "interval_minutes": self.default_interval}


class ContentFeedManager:
    def __init__(self, db_factory, notifier=None):
        self._db_factory = db_factory
        self._notifier = notifier
        self._feeds: dict[str, ContentFeed] = {}
        self._last_check: dict[str, datetime] = {}

    def register_feed(self, feed: ContentFeed) -> None:
        self._feeds[feed.name] = feed

    async def initialize(self) -> None:
        """Load feed_configs from DB, insert defaults for new feeds."""
        db: aiosqlite.Connection = await self._db_factory()
        try:
            cursor = await db.execute("SELECT feed_name FROM feed_configs")
            rows = await cursor.fetchall()
            existing = {row[0] for row in rows}

            for name, feed in self._feeds.items():
                if name not in existing:
                    await db.execute(
                        "INSERT INTO feed_configs (feed_name, config, enabled) VALUES (?, ?, 1)",
                        (name, json.dumps(feed.get_default_config())),
                    )
            await db.commit()
        finally:
            await db.close()
        logger.info(f"ContentFeedManager initialized with feeds: {list(self._feeds)}")

    async def check_feed(self, feed_name: str) -> None:
        """Fetch new items from feed, dedup, and send to Telegram."""
        feed = self._feeds.get(feed_name)
        if not feed:
            return

        # Check if feed is enabled in DB
        db: aiosqlite.Connection = await self._db_factory()
        try:
            cursor = await db.execute(
                "SELECT enabled FROM feed_configs WHERE feed_name=?", (feed_name,)
            )
            row = await cursor.fetchone()
            if row and not bool(row[0]):
                return
        finally:
            await db.close()

        try:
            items = await feed.fetch()
        except Exception as e:
            logger.warning(f"Feed '{feed_name}' fetch failed: {e}")
            return

        self._last_check[feed_name] = datetime.now(timezone.utc)

        for item in items:
            delivered = await self._try_store_item(feed_name, item)
            if delivered and self._notifier:
                msg = self._format_item(item)
                await self._notifier.send(msg, parse_mode="HTML")

    async def _try_store_item(self, feed_name: str, item: ContentItem) -> bool:
        """Insert item into content_items. Returns True if it was new (not duplicate)."""
        db: aiosqlite.Connection = await self._db_factory()
        try:
            cursor = await db.execute(
                """INSERT OR IGNORE INTO content_items
                   (feed_name, item_id, title, body, url, image_url, tags, delivered)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 1)""",
                (
                    feed_name,
                    item.id,
                    item.title,
                    item.body,
                    item.url,
                    item.image_url,
                    json.dumps(item.tags),
                ),
            )
            await db.commit()
            return cursor.rowcount > 0
        except Exception as e:
            logger.warning(f"Failed to store content item '{item.id}': {e}")
            return False
        finally:
            await db.close()

    def _format_item(self, item: ContentItem) -> str:
        parts = [f"<b>{item.title}</b>"]
        if item.body:
            parts.append(item.body)
        if item.url:
            parts.append(f'<a href="{item.url}">Source</a>')
        return "\n".join(parts)

    def get_feeds(self) -> dict[str, ContentFeed]:
        """Public accessor for registered feeds."""
        return dict(self._feeds)

    def has_feed(self, feed_name: str) -> bool:
        return feed_name in self._feeds

    async def get_feed_status(self) -> dict:
        """Return dict of feed_name -> {enabled, last_check, items_count}."""
        db: aiosqlite.Connection = await self._db_factory()
        try:
            cursor = await db.execute("SELECT feed_name, enabled FROM feed_configs")
            config_rows = await cursor.fetchall()
            config_map = {row[0]: bool(row[1]) for row in config_rows}

            cursor = await db.execute(
                "SELECT feed_name, COUNT(*) FROM content_items GROUP BY feed_name"
            )
            count_rows = await cursor.fetchall()
            count_map = {row[0]: row[1] for row in count_rows}
        finally:
            await db.close()

        result = {}
        for name in self._feeds:
            last = self._last_check.get(name)
            result[name] = {
                "enabled": config_map.get(name, True),
                "last_check": last.isoformat() if last else None,
                "items_count": count_map.get(name, 0),
            }
        return result

    async def toggle_feed(self, feed_name: str, enabled: bool) -> str:
        """Enable or disable a feed by name."""
        if feed_name not in self._feeds:
            return f"Feed '{feed_name}' not found"
        db: aiosqlite.Connection = await self._db_factory()
        try:
            await db.execute(
                """INSERT INTO feed_configs (feed_name, config, enabled) VALUES (?, '{}', ?)
                   ON CONFLICT(feed_name) DO UPDATE SET enabled=excluded.enabled, updated_at=CURRENT_TIMESTAMP""",
                (feed_name, int(enabled)),
            )
            await db.commit()
        finally:
            await db.close()
        state = "enabled" if enabled else "disabled"
        logger.info(f"Feed '{feed_name}' {state}")
        return f"Feed '{feed_name}' {state}"
