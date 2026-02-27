import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import aiosqlite

from .monitors import BaseMonitor, SystemMonitor, CryptoMonitor, NewsMonitor
from config import settings

logger = logging.getLogger(__name__)

_MONITOR_CLASSES = {
    "system": SystemMonitor,
    "crypto": CryptoMonitor,
    "news": NewsMonitor,
}

_DEDUP_HOURS = 2


class SymbiontEngine:
    def __init__(self, notifier, user_id: int, db_factory, scheduler, provider_router=None):
        self.monitors: dict[str, BaseMonitor] = {}
        self.habit_tracker = None    # set externally
        self.briefing = None         # set externally
        self.content_manager = None  # set externally
        self._notifier = notifier
        self._user_id = user_id
        self._db_factory = db_factory
        self._scheduler = scheduler
        self._router = provider_router
        self._shown_suggestions: set[str] = set()  # track sent suggestion keys

    async def initialize(self):
        """Load monitor configs from DB, register default monitors, schedule jobs."""
        db: aiosqlite.Connection = await self._db_factory()
        try:
            cursor = await db.execute(
                "SELECT monitor_type, config, enabled FROM monitor_configs"
            )
            rows = await cursor.fetchall()
            db_configs = {row[0]: (json.loads(row[1]), bool(row[2])) for row in rows}
        finally:
            await db.close()

        for name, cls in _MONITOR_CLASSES.items():
            if name in db_configs:
                raw_config, enabled = db_configs[name]
                if not enabled:
                    logger.info(f"Monitor '{name}' disabled in DB, skipping")
                    continue
                instance = cls(config=raw_config)
            else:
                instance = cls()
                await self._save_monitor_config(name, instance.get_default_config())
            self.monitors[name] = instance

        self._schedule_monitors()
        logger.info(f"SymbiontEngine initialized with monitors: {list(self.monitors)}")

    async def _save_monitor_config(self, monitor_type: str, config: dict):
        db: aiosqlite.Connection = await self._db_factory()
        try:
            await db.execute(
                """INSERT INTO monitor_configs (monitor_type, config, enabled)
                   VALUES (?, ?, 1)
                   ON CONFLICT(monitor_type) DO UPDATE SET
                     config=excluded.config, updated_at=CURRENT_TIMESTAMP""",
                (monitor_type, json.dumps(config)),
            )
            await db.commit()
        finally:
            await db.close()

    def _schedule_monitors(self):
        interval_map = {
            "system": settings.monitor_system_interval,
            "crypto": settings.monitor_crypto_interval,
            "news": settings.monitor_news_interval,
        }
        for name, monitor in self.monitors.items():
            interval = interval_map.get(name, monitor.default_interval)
            job_id = f"symbiont_monitor_{name}"
            self._scheduler.add_job(
                self._run_monitor,
                "interval",
                minutes=interval,
                id=job_id,
                replace_existing=True,
                args=[name],
            )
            logger.info(f"Scheduled monitor '{name}' every {interval} min")

    async def _run_monitor(self, name: str):
        monitor = self.monitors.get(name)
        if not monitor:
            return
        try:
            alerts = await monitor.check()
        except Exception as e:
            logger.warning(f"Monitor '{name}' check raised: {e}")
            return

        sent_any = False
        merged_data: dict = {}
        for alert in alerts:
            if await self._is_duplicate(name, alert.key):
                continue
            await self._save_alert(name, alert.key, alert)
            await self.send_alert(alert.message)
            sent_any = True
            if hasattr(alert, "data") and alert.data:
                merged_data.update(alert.data)
        if sent_any and name == "system" and self._notifier and hasattr(self._notifier, "send_dashboard_update"):
            await self._notifier.send_dashboard_update("system", merged_data)

    async def _is_duplicate(self, monitor_type: str, alert_key: str) -> bool:
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=_DEDUP_HOURS)).isoformat()
        db: aiosqlite.Connection = await self._db_factory()
        try:
            cursor = await db.execute(
                "SELECT id FROM monitor_alerts WHERE monitor_type=? AND alert_key=? AND created_at>?",
                (monitor_type, alert_key, cutoff),
            )
            row = await cursor.fetchone()
            return row is not None
        finally:
            await db.close()

    async def _save_alert(self, monitor_type: str, alert_key: str, alert):
        db: aiosqlite.Connection = await self._db_factory()
        try:
            await db.execute(
                "INSERT INTO monitor_alerts (monitor_type, alert_key, alert_data, delivered) VALUES (?, ?, ?, 1)",
                (monitor_type, alert_key, json.dumps(alert.data)),
            )
            await db.commit()
        finally:
            await db.close()

    async def on_user_message(self, text: str, tool_calls: list[str] = None):
        """Called after each user interaction — feeds habit tracker."""
        if self.habit_tracker:
            await self.habit_tracker.track_interaction(text, tool_calls or [])

    async def analyze_habits(self):
        """Run habit pattern decay/cleanup, then send any new automation suggestions."""
        if not self.habit_tracker:
            return
        await self.habit_tracker.analyze_patterns()
        await self.check_suggestions()

    async def check_suggestions(self):
        """Send unseen automation suggestions from confirmed habits."""
        if not self.habit_tracker:
            return
        suggestions = await self.habit_tracker.suggest_automation()
        for s in suggestions:
            key = s["monitor_type"] + ":" + s["action"]
            if key in self._shown_suggestions:
                continue
            self._shown_suggestions.add(key)
            await self.send_alert(s["message"])
            logger.info("Automation suggestion sent: %s", key)

    async def send_alert(self, text: str, parse_mode: str = "HTML"):
        """Send proactive notification via NotificationService."""
        if self._notifier:
            await self._notifier.send(text, parse_mode=parse_mode)

    async def check_monitors(self):
        """Run all enabled monitors, deduplicate alerts, send if triggered."""
        for name in list(self.monitors):
            await self._run_monitor(name)

    async def get_monitor_status(self) -> str:
        """Return human-readable status of all monitors."""
        if not self.monitors:
            return "Мониторы не активны."
        lines = ["<b>Статус мониторов:</b>"]
        for name, monitor in self.monitors.items():
            lines.append(f"• <b>{name}</b> — активен (каждые {monitor.default_interval} мин)")
        return "\n".join(lines)

    async def configure_monitor(self, monitor_type: str, enabled: Optional[bool] = None, config: Optional[dict] = None):
        """Update monitor configuration in DB and live instance."""
        db: aiosqlite.Connection = await self._db_factory()
        try:
            cursor = await db.execute(
                "SELECT config, enabled FROM monitor_configs WHERE monitor_type=?",
                (monitor_type,),
            )
            row = await cursor.fetchone()
            if row:
                current_config = json.loads(row[0])
                current_enabled = bool(row[1])
            else:
                cls = _MONITOR_CLASSES.get(monitor_type)
                if not cls:
                    return
                instance = cls()
                current_config = instance.get_default_config()
                current_enabled = True

            if config:
                current_config.update(config)
            if enabled is not None:
                current_enabled = enabled

            await db.execute(
                """INSERT INTO monitor_configs (monitor_type, config, enabled)
                   VALUES (?, ?, ?)
                   ON CONFLICT(monitor_type) DO UPDATE SET
                     config=excluded.config, enabled=excluded.enabled, updated_at=CURRENT_TIMESTAMP""",
                (monitor_type, json.dumps(current_config), int(current_enabled)),
            )
            await db.commit()
        finally:
            await db.close()

        # Update live instance
        if monitor_type in self.monitors:
            self.monitors[monitor_type]._config = current_config
        elif current_enabled and monitor_type in _MONITOR_CLASSES:
            cls = _MONITOR_CLASSES[monitor_type]
            instance = cls(config=current_config)
            self.monitors[monitor_type] = instance
            self._schedule_monitors()

