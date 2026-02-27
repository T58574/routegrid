import asyncio
import logging
from typing import Optional, TYPE_CHECKING
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from config import settings
from memory.db import cleanup_old_data

if TYPE_CHECKING:
    from symbiont.engine import SymbiontEngine

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler()

_notifier = None
_symbiont_engine: Optional["SymbiontEngine"] = None
_content_manager = None


def set_bot_ref(bot, user_id: int) -> None:
    """Kept for backwards compat — notifier is preferred. Does nothing now."""
    pass


def set_notifier(notifier) -> None:
    """Set the NotificationService for scheduled alert messages."""
    global _notifier
    _notifier = notifier


def set_symbiont_engine(engine: "SymbiontEngine") -> None:
    """Set the SymbiontEngine reference for briefing and habit jobs."""
    global _symbiont_engine
    _symbiont_engine = engine


async def _send_alert(text: str) -> None:
    """Send a notification via NotificationService."""
    if _notifier:
        await _notifier.send(text)


async def send_daily_digest() -> None:
    """Send morning briefing via SymbiontEngine, or fallback to raw digest."""
    if _symbiont_engine and _symbiont_engine.briefing:
        try:
            prefs = getattr(_symbiont_engine.briefing, "_prefs", {})
            city = prefs.get("city", "") or settings.default_city
            text = await _symbiont_engine.briefing.generate(
                habit_tracker=_symbiont_engine.habit_tracker,
                monitors=_symbiont_engine.monitors,
                city=city,
                content_manager=getattr(_symbiont_engine, "content_manager", None),
            )
            await _symbiont_engine.send_alert(text, parse_mode="HTML")
            logger.info("Morning briefing sent")
            return
        except Exception as e:
            logger.warning(f"Briefing generation failed, using fallback: {e}")

    # Fallback: raw system digest
    import psutil
    import platform
    from datetime import datetime

    cpu = await asyncio.to_thread(psutil.cpu_percent, interval=1)
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("C:\\")
    uptime_seconds = psutil.boot_time()
    boot_time = datetime.fromtimestamp(uptime_seconds).strftime("%Y-%m-%d %H:%M")

    text = (
        f"Good morning! Daily digest:\n\n"
        f"System: {platform.node()}\n"
        f"Boot time: {boot_time}\n"
        f"CPU: {cpu}%\n"
        f"RAM: {mem.percent}% ({mem.used // (1024**3)}GB / {mem.total // (1024**3)}GB)\n"
        f"Disk: {disk.percent}% ({disk.free // (1024**3)}GB free)"
    )
    await _send_alert(text)
    logger.info("Daily digest sent (fallback)")


async def run_habit_analysis() -> None:
    """Periodic habit pattern analysis, decay, and automation suggestions."""
    if _symbiont_engine:
        try:
            await _symbiont_engine.analyze_habits()
            logger.info("Habit analysis complete")
        except Exception as e:
            logger.warning(f"Habit analysis failed: {e}")


async def check_system_health() -> None:
    """Periodic system health check - alert on high CPU/RAM/disk."""
    import psutil

    cpu = await asyncio.to_thread(psutil.cpu_percent, interval=1)
    mem = psutil.virtual_memory().percent
    disk = psutil.disk_usage("C:\\").percent

    alerts = []
    if cpu > 90:
        alerts.append(f"CPU: {cpu}%")
    if mem > 90:
        alerts.append(f"RAM: {mem}%")
    if disk > 95:
        alerts.append(f"Disk: {disk}%")

    if alerts:
        text = f"System health alert!\n" + "\n".join(alerts)
        await _send_alert(text)
        logger.warning(f"System health alert: {', '.join(alerts)}")


async def send_mood_check_job() -> None:
    """Send evening mood check to user."""
    from interfaces.telegram_bot import send_mood_check
    try:
        await send_mood_check()
        logger.info("Mood check sent")
    except Exception as e:
        logger.warning(f"Mood check failed: {e}")


async def run_db_cleanup() -> None:
    """Daily cleanup of old database records."""
    try:
        counts = await cleanup_old_data()
        total = sum(counts.values())
        if total > 0:
            logger.info(f"DB cleanup: removed {total} old records ({counts})")
    except Exception as e:
        logger.warning(f"DB cleanup failed: {e}")


def get_scheduler() -> AsyncIOScheduler:
    """Return the scheduler instance (used by reminders)."""
    return scheduler


def setup_scheduler(engine: Optional["SymbiontEngine"] = None, content_manager=None) -> None:
    """Configure and start scheduled jobs."""
    global _content_manager
    if engine is not None:
        set_symbiont_engine(engine)
    if content_manager is not None:
        _content_manager = content_manager

    if scheduler.running:
        logger.warning("Scheduler already running, skipping setup")
        return
    scheduler.add_job(check_system_health, "interval", minutes=30, id="health_check", replace_existing=True)
    scheduler.add_job(
        send_daily_digest, "cron", hour=9, minute=0,
        id="daily_digest", replace_existing=True,
        timezone="Europe/Moscow",
    )
    scheduler.add_job(
        run_habit_analysis, "interval", hours=1,
        id="habit_analysis", replace_existing=True,
    )

    try:
        _parts = settings.mood_check_time.split(":")
        mood_hour, mood_minute = int(_parts[0]), int(_parts[1])
    except (IndexError, ValueError):
        logger.warning(f"Invalid mood_check_time '{settings.mood_check_time}', using 21:00")
        mood_hour, mood_minute = 21, 0
    scheduler.add_job(
        send_mood_check_job, "cron",
        hour=mood_hour, minute=mood_minute,
        timezone="Asia/Yekaterinburg",
        id="mood_check", replace_existing=True,
    )
    scheduler.add_job(
        run_db_cleanup, "cron", hour=3, minute=0,
        id="db_cleanup", replace_existing=True,
        timezone="Europe/Moscow",
    )

    # Schedule feed check jobs
    if content_manager is not None:
        for feed_name, feed in content_manager.get_feeds().items():
            scheduler.add_job(
                content_manager.check_feed,
                "interval",
                minutes=feed.default_interval,
                args=[feed_name],
                id=f"feed_{feed_name}",
                replace_existing=True,
            )
            logger.info(f"Scheduled feed '{feed_name}' every {feed.default_interval} min")

    scheduler.start()
    logger.info("Scheduler started with jobs: health_check, daily_digest, habit_analysis, mood_check, db_cleanup")
