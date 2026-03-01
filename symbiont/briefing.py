import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import aiosqlite
import psutil

from providers.base import TaskType, Message

logger = logging.getLogger(__name__)


class BriefingGenerator:
    def __init__(self, provider_router, db_factory):
        self._router = provider_router
        self._db_factory = db_factory
        self._prefs: dict = {}
        self._gamification_engine = None  # set via set_gamification_engine()
        self._gamification_project: str = "nexus"  # default project name

    def set_gamification_engine(self, engine, project: str = "nexus") -> None:
        """Attach a GamificationEngine instance for briefing integration."""
        self._gamification_engine = engine
        self._gamification_project = project

    async def set_preference(self, key: str, value: str) -> None:
        self._prefs[key] = value

    async def generate(self, habit_tracker=None, monitors: dict = None, city: str = "", content_manager=None) -> str:
        sections = []

        if city:
            weather = await self._get_weather(city)
            if weather:
                sections.append(("weather", weather))

        reminders = await self._get_today_reminders()
        if reminders:
            sections.append(("reminders", reminders))

        todos = await self._get_active_todos()
        if todos:
            sections.append(("todos", todos))

        gamification = await self._get_gamification_section()
        if gamification:
            sections.append(("gamification", gamification))

        if monitors and "crypto" in monitors:
            crypto = await self._get_crypto_snapshot(monitors["crypto"])
            if crypto:
                sections.append(("crypto", crypto))

        system = await self._get_system_status()
        sections.append(("system", system))

        alerts = await self._get_pending_alerts()
        if alerts:
            sections.append(("alerts", alerts))

        if content_manager is not None:
            apod = await self._get_content_item(content_manager, "nasa_apod")
            if apod:
                url_part = f"\n{apod.url}" if apod.url else ""
                sections.append(("photo_of_day", f"NASA: {apod.title}\n{apod.body}{url_part}"))

            puzzle = await self._get_content_item(content_manager, "lichess_puzzle")
            if puzzle:
                sections.append(("chess_puzzle", f"Puzzle: {puzzle.body}\n{puzzle.url}"))

            quote = await self._get_content_item(content_manager, "stoic_quote")
            if quote:
                sections.append(("stoic_quote", f'"{quote.body}" — {quote.title}'))

        raw_data = "\n\n".join(f"[{name}]\n{data}" for name, data in sections)
        briefing = await self._llm_summarize(raw_data)
        return briefing or self._fallback_format(sections)

    async def _get_content_item(self, content_manager, feed_name: str):
        """Get latest item from a feed via DB cache, or fetch fresh if none cached."""
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
        db: aiosqlite.Connection = await self._db_factory()
        try:
            cursor = await db.execute(
                "SELECT title, body, url, image_url FROM content_items "
                "WHERE feed_name=? AND created_at>? ORDER BY id DESC LIMIT 1",
                (feed_name, cutoff),
            )
            row = await cursor.fetchone()
        finally:
            await db.close()

        if row:
            from symbiont.feeds import ContentItem
            return ContentItem(id=feed_name, title=row[0], body=row[1] or "", url=row[2], image_url=row[3], source=feed_name)

        # No cached item — try fresh fetch
        feed = content_manager.get_feeds().get(feed_name)
        if feed:
            try:
                items = await feed.fetch()
                return items[0] if items else None
            except Exception as e:
                logger.warning(f"Fresh fetch for '{feed_name}' failed: {e}")
        return None

    async def _llm_summarize(self, raw_data: str) -> str | None:
        if not self._router:
            return None
        try:
            route = self._router.select_provider(TaskType.CHAT, prefer_light=True)
            if not route:
                return None
            provider, model = route
            prompt = (
                "Сгенерируй краткий утренний брифинг на основе данных ниже. "
                "Формат: Telegram-friendly, до 600 символов, по-русски, с эмодзи. "
                "Не перечисляй секции формально — сделай естественный текст. "
                "Если есть секция photo_of_day — упомяни название и дай ссылку. "
                "Если есть chess_puzzle — упомяни рейтинг и дай ссылку решить. "
                "Если есть stoic_quote — процитируй и добавь 1-2 предложения своей интерпретации. "
                "Если есть gamification — вставь прогресс (уровень, XP, стрик) компактно с эмодзи.\n\n"
                f"{raw_data}"
            )
            messages = [
                Message(role="system", content="Ты генератор кратких брифингов."),
                Message(role="user", content=prompt),
            ]
            result = await provider.complete(messages=messages, model=model)
            if result and result.content:
                return result.content[:800]
        except Exception as e:
            logger.warning(f"BriefingGenerator LLM failed: {e}")
        return None

    def _fallback_format(self, sections: list) -> str:
        lines = ["Доброе утро! Вот твой брифинг:\n"]
        for _, data in sections:
            lines.append(f"▸ {data}")
        return "\n".join(lines)

    async def _get_weather(self, city: str) -> str | None:
        try:
            from tools.weather import get_weather
            return await get_weather(city)
        except Exception as e:
            logger.warning(f"Weather fetch failed: {e}")
            return None

    async def _get_today_reminders(self) -> str | None:
        today = datetime.now().strftime("%Y-%m-%d")
        db: aiosqlite.Connection = await self._db_factory()
        try:
            cursor = await db.execute(
                "SELECT text, remind_at FROM reminders WHERE is_done=0 AND remind_at LIKE ? ORDER BY remind_at LIMIT 5",
                (f"{today}%",),
            )
            rows = await cursor.fetchall()
        finally:
            await db.close()
        if not rows:
            return None
        lines = [f"• {row[0]} ({row[1][11:16]})" for row in rows]
        return "Напоминания на сегодня:\n" + "\n".join(lines)

    async def _get_active_todos(self) -> str | None:
        db: aiosqlite.Connection = await self._db_factory()
        try:
            cursor = await db.execute(
                "SELECT title FROM notes WHERE is_done=0 ORDER BY created_at DESC LIMIT 5"
            )
            rows = await cursor.fetchall()
        finally:
            await db.close()
        if not rows:
            return None
        lines = [f"• {row[0]}" for row in rows]
        return "Активные задачи:\n" + "\n".join(lines)

    async def _get_gamification_section(self) -> str | None:
        """Build a concise gamification progress section for the briefing."""
        if not self._gamification_engine:
            return None
        try:
            profile = await self._gamification_engine.get_profile(self._gamification_project)
        except (ValueError, Exception) as e:
            logger.debug(f"Gamification profile unavailable: {e}")
            return None

        if not profile:
            return "🎮 Прогресс: Начни кодить чтобы получить XP!"

        xp = profile.get("xp", 0)
        level = profile.get("level", 1)
        level_name = profile.get("level_name", "Intern")
        progress_pct = profile.get("level_progress_pct", 0)
        streak_cur = profile.get("streak_current", 0)
        next_xp = profile.get("next_level_xp", 0)
        prev_xp = profile.get("prev_level_xp", 0)

        # Text progress bar: 10 chars wide
        filled = progress_pct // 10
        bar = "█" * filled + "░" * (10 - filled)

        # Max level check (level 15 = NEXUS One)
        if level >= 15:
            level_line = f"Ур.{level} {level_name} — MAX ⭐ ({xp} XP)"
        else:
            level_line = f"Ур.{level} {level_name} [{bar}] {xp}/{next_xp} XP"

        lines = [f"🎮 {level_line}"]

        # Streak info
        if streak_cur > 0:
            lines.append(f"🔥 Стрик: {streak_cur} дн.")

        # Recent achievements (unlocked in last 7 days)
        try:
            achievements = await self._gamification_engine.get_achievements(self._gamification_project)
            recent = []
            cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
            for ach in achievements:
                if ach.get("unlocked") and ach.get("unlocked_at") and ach["unlocked_at"] > cutoff:
                    recent.append(f"{ach.get('icon', '🏆')} {ach['name']}")
            if recent:
                lines.append("Новые: " + ", ".join(recent[:3]))
        except Exception as e:
            logger.debug(f"Gamification achievements unavailable: {e}")

        return "\n".join(lines)

    async def _get_crypto_snapshot(self, crypto_monitor) -> str | None:
        prices = getattr(crypto_monitor, "_last_prices", {})
        if not prices:
            return None
        parts = [f"{coin.capitalize()}: ${price:,.0f}" for coin, price in prices.items()]
        return "Крипто: " + ", ".join(parts)

    async def _get_system_status(self) -> str:
        try:
            cpu = await asyncio.to_thread(psutil.cpu_percent, interval=0.5)
            mem = psutil.virtual_memory()
            disk = psutil.disk_usage("C:\\")
            return (
                f"CPU: {cpu:.0f}%, RAM: {mem.percent:.0f}% "
                f"({mem.used // (1024**3)}/{mem.total // (1024**3)}GB), "
                f"Диск: {disk.percent:.0f}% ({disk.free // (1024**3)}GB свободно)"
            )
        except Exception as e:
            logger.warning(f"System status failed: {e}")
            return "Системная информация недоступна"

    async def _get_pending_alerts(self) -> str | None:
        db: aiosqlite.Connection = await self._db_factory()
        try:
            cursor = await db.execute(
                "SELECT monitor_type, alert_key FROM monitor_alerts WHERE delivered=0 LIMIT 5"
            )
            rows = await cursor.fetchall()
            if rows:
                await db.execute("UPDATE monitor_alerts SET delivered=1 WHERE delivered=0")
                await db.commit()
        finally:
            await db.close()
        if not rows:
            return None
        lines = [f"• [{row[0]}] {row[1]}" for row in rows]
        return "Непрочитанные алерты:\n" + "\n".join(lines)
