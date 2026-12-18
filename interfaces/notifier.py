"""Notification service — WebSocket events + Telegram alerts."""

import asyncio
import json
import logging
import time
from typing import Optional

logger = logging.getLogger(__name__)

_DASHBOARD_THROTTLE_SEC = 30


class NotificationService:
    """Sends notifications to all connected WebSocket clients and optionally Telegram bot."""

    def __init__(self):
        self._bot = None
        self._chat_id: Optional[int] = None
        self._ws_connections: set = set()
        self._lock = asyncio.Lock()
        self._dashboard_last_push: dict[str, float] = {}

    def set_bot(self, bot, chat_id: int) -> None:
        """Attach Telegram bot instance and target chat_id."""
        self._bot = bot
        self._chat_id = chat_id

    async def register_ws(self, ws) -> None:
        async with self._lock:
            self._ws_connections.add(ws)

    async def unregister_ws(self, ws) -> None:
        async with self._lock:
            self._ws_connections.discard(ws)

    async def send(self, text: str, parse_mode: Optional[str] = None) -> None:
        """Send notification to all WebSocket clients and Telegram bot."""
        await self._send_ws(text)
        await self._send_telegram(text, parse_mode)

    async def send_web_only(self, text: str) -> None:
        """Send notification only to WebSocket clients."""
        await self._send_ws(text)

    async def _send_ws(self, text: str) -> None:
        payload = json.dumps({"type": "notification", "text": text, "html": False})
        async with self._lock:
            dead = set()
            for ws in self._ws_connections:
                try:
                    await ws.send_text(payload)
                except Exception:
                    dead.add(ws)
            self._ws_connections -= dead

    async def send_event(self, event_type: str, data: dict) -> None:
        payload = json.dumps({"type": event_type, **data})
        async with self._lock:
            dead = set()
            for ws in self._ws_connections:
                try:
                    await ws.send_text(payload)
                except Exception:
                    dead.add(ws)
            self._ws_connections -= dead

    async def send_dashboard_update(self, section: str, data: dict) -> None:
        """Push a dashboard_update event, throttled to once per section per 30s."""
        now = time.monotonic()
        if now - self._dashboard_last_push.get(section, 0.0) < _DASHBOARD_THROTTLE_SEC:
            return
        self._dashboard_last_push[section] = now
        await self.send_event("dashboard_update", {"section": section, "data": data})

    @property
    def is_telegram_ready(self) -> bool:
        """Check if Telegram bot is wired and ready to send."""
        return self._bot is not None and self._chat_id is not None

    async def close(self) -> None:
        """Close Telegram bot session (call on shutdown)."""
        if self._bot and hasattr(self._bot, "session") and self._bot.session:
            await self._bot.session.close()

    async def _send_telegram(self, text: str, parse_mode: Optional[str]) -> None:
        if not self._bot or not self._chat_id:
            logger.debug("Telegram send skipped: bot not configured")
            return
        try:
            await self._bot.send_message(self._chat_id, text, parse_mode=parse_mode)
        except Exception as e:
            logger.warning(f"NotificationService: telegram send failed: {e}")
