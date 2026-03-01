import asyncio
import logging
import time
import traceback
from functools import wraps
from typing import Optional, TYPE_CHECKING

from apscheduler.events import (
    EVENT_JOB_ERROR,
    EVENT_JOB_EXECUTED,
    EVENT_JOB_MISSED,
    JobExecutionEvent,
)
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from config import settings
from memory.db import cleanup_old_data
from memory.maintenance import run_memory_maintenance
from scheduler.metrics import scheduler_metrics

if TYPE_CHECKING:
    from symbiont.engine import SymbiontEngine

logger = logging.getLogger(__name__)

# ── Scheduler with sane defaults ─────────────────────────────────
scheduler = AsyncIOScheduler(
    job_defaults={
        "coalesce": True,           # merge missed runs into one
        "max_instances": 1,         # no overlapping executions
        "misfire_grace_time": 600,  # 10 min grace period
    },
    timezone="Europe/Moscow",
)

_notifier = None
_symbiont_engine: Optional["SymbiontEngine"] = None
_content_manager = None
_soul_engine = None
_memory_extractor = None
_memory_manager = None

# ── Critical jobs that deserve automatic retry ───────────────────
_CRITICAL_JOBS = {"daily_digest", "mood_check", "reminder_"}
_RETRY_ATTEMPTS = 3
_RETRY_BASE_DELAY = 2  # seconds, exponential backoff


# ── Event listener → metrics ─────────────────────────────────────

def _job_event_listener(event: JobExecutionEvent) -> None:
    """APScheduler event listener that feeds SchedulerMetrics."""
    job_id = event.job_id

    if event.code == EVENT_JOB_EXECUTED:
        duration = 0.0
        if hasattr(event, "scheduled_run_time") and event.scheduled_run_time:
            # approximate duration = now - scheduled_run_time
            try:
                import datetime as _dt
                now = _dt.datetime.now(_dt.timezone.utc)
                srt = event.scheduled_run_time
                if srt.tzinfo is None:
                    srt = srt.replace(tzinfo=_dt.timezone.utc)
                duration = max(0.0, (now - srt).total_seconds())
            except Exception:
                pass
        scheduler_metrics.record_executed(job_id, duration)

    elif event.code == EVENT_JOB_ERROR:
        exc_text = str(event.exception) if event.exception else "unknown"
        tb_text = ""
        if event.traceback:
            tb_text = event.traceback
        scheduler_metrics.record_failed(job_id, exc_text, tb_text)
        logger.error("Scheduler job %s FAILED: %s", job_id, exc_text)

    elif event.code == EVENT_JOB_MISSED:
        scheduler_metrics.record_missed(job_id)


# ── Retry decorator for critical async jobs ──────────────────────

def _with_retry(job_name: str, max_attempts: int = _RETRY_ATTEMPTS):
    """Decorator: retry an async job function with exponential backoff."""
    def decorator(fn):
        @wraps(fn)
        async def wrapper(*args, **kwargs):
            last_exc = None
            for attempt in range(1, max_attempts + 1):
                try:
                    return await fn(*args, **kwargs)
                except Exception as e:
                    last_exc = e
                    if attempt < max_attempts:
                        delay = _RETRY_BASE_DELAY ** attempt
                        logger.warning(
                            "%s attempt %d/%d failed: %s — retrying in %ds",
                            job_name, attempt, max_attempts, e, delay,
                        )
                        await asyncio.sleep(delay)
                    else:
                        logger.error(
                            "%s exhausted all %d attempts. Last error: %s",
                            job_name, max_attempts, e,
                        )
            raise last_exc  # let APScheduler event listener capture it
        return wrapper
    return decorator


# ── Dependency setters (unchanged API) ───────────────────────────

def set_soul_engine(engine) -> None:
    global _soul_engine
    _soul_engine = engine


def set_memory_extractor(extractor) -> None:
    global _memory_extractor
    _memory_extractor = extractor


def set_memory_manager(manager) -> None:
    """Set MemoryManager reference for TTL/LFU eviction in maintenance jobs."""
    global _memory_manager
    _memory_manager = manager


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


# ── Job functions ────────────────────────────────────────────────

@_with_retry("daily_digest")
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
        text = "System health alert!\n" + "\n".join(alerts)
        await _send_alert(text)
        logger.warning(f"System health alert: {', '.join(alerts)}")


@_with_retry("mood_check")
async def send_mood_check_job() -> None:
    """Send evening mood check to user."""
    from interfaces.telegram_bot import send_mood_check

    await send_mood_check()
    logger.info("Mood check sent")


async def run_memory_maintenance_job() -> None:
    try:
        counts = await run_memory_maintenance(memory_manager=_memory_manager)
        total = sum(counts.values())
        if total > 0:
            logger.info(f"Memory maintenance complete: {counts}")
    except Exception as e:
        logger.warning(f"Memory maintenance failed: {e}")


async def run_soul_reflection_job() -> None:
    if not _soul_engine:
        return
    try:
        from memory.timeline import get_timeline_stats

        stats = await get_timeline_stats("day")
        router = getattr(_soul_engine, "_router", None)
        observations = await _soul_engine.reflect(router, stats)
        if observations:
            await _soul_engine.apply_reflections(observations)
            logger.info(f"Soul reflection complete: {len(observations)} observations")
    except Exception as e:
        logger.warning(f"Soul reflection failed: {e}")


async def run_db_cleanup() -> None:
    """Daily cleanup of old database records."""
    try:
        counts = await cleanup_old_data()
        total = sum(counts.values())
        if total > 0:
            logger.info(f"DB cleanup: removed {total} old records ({counts})")
    except Exception as e:
        logger.warning(f"DB cleanup failed: {e}")


# ── Public API ───────────────────────────────────────────────────

def get_scheduler() -> AsyncIOScheduler:
    """Return the scheduler instance (used by reminders)."""
    return scheduler


def get_metrics_summary() -> dict:
    """Return scheduler metrics summary for status/dashboard."""
    return scheduler_metrics.get_summary()


def get_metrics_per_job() -> dict:
    """Return per-job metrics breakdown."""
    return scheduler_metrics.get_per_job()


def get_metrics_status_line() -> str:
    """Return compact status line: 'executed/failed/missed'."""
    return scheduler_metrics.format_status_line()


# ── Setup ────────────────────────────────────────────────────────

def setup_scheduler(
    engine: Optional["SymbiontEngine"] = None, content_manager=None
) -> None:
    """Configure and start scheduled jobs."""
    global _content_manager
    if engine is not None:
        set_symbiont_engine(engine)
    if content_manager is not None:
        _content_manager = content_manager

    if scheduler.running:
        logger.warning("Scheduler already running, skipping setup")
        return

    # Register event listeners for metrics
    scheduler.add_listener(
        _job_event_listener,
        EVENT_JOB_EXECUTED | EVENT_JOB_ERROR | EVENT_JOB_MISSED,
    )

    scheduler.add_job(
        check_system_health,
        "interval",
        minutes=30,
        id="health_check",
        replace_existing=True,
    )
    scheduler.add_job(
        send_daily_digest,
        "cron",
        hour=9,
        minute=0,
        id="daily_digest",
        replace_existing=True,
        timezone="Europe/Moscow",
    )
    scheduler.add_job(
        run_habit_analysis,
        "interval",
        hours=1,
        id="habit_analysis",
        replace_existing=True,
    )

    try:
        _parts = settings.mood_check_time.split(":")
        mood_hour, mood_minute = int(_parts[0]), int(_parts[1])
    except (IndexError, ValueError):
        logger.warning(
            f"Invalid mood_check_time '{settings.mood_check_time}', using 21:00"
        )
        mood_hour, mood_minute = 21, 0
    scheduler.add_job(
        send_mood_check_job,
        "cron",
        hour=mood_hour,
        minute=mood_minute,
        timezone="Asia/Yekaterinburg",
        id="mood_check",
        replace_existing=True,
    )
    scheduler.add_job(
        run_db_cleanup,
        "cron",
        hour=3,
        minute=0,
        id="db_cleanup",
        replace_existing=True,
        timezone="Europe/Moscow",
    )
    scheduler.add_job(
        run_memory_maintenance_job,
        "cron",
        hour=4,
        minute=0,
        id="memory_maintenance",
        replace_existing=True,
        timezone="Europe/Moscow",
    )
    try:
        _soul_parts = settings.soul_reflection_time.split(":")
        soul_hour, soul_minute = int(_soul_parts[0]), int(_soul_parts[1])
    except (IndexError, ValueError, AttributeError):
        soul_hour, soul_minute = 23, 0
    scheduler.add_job(
        run_soul_reflection_job,
        "cron",
        hour=soul_hour,
        minute=soul_minute,
        id="soul_reflection",
        replace_existing=True,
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
            logger.info(
                f"Scheduled feed '{feed_name}' every {feed.default_interval} min"
            )

    scheduler.start()
    logger.info(
        "Scheduler started with metrics listener | jobs: health_check, daily_digest, "
        "habit_analysis, mood_check, db_cleanup, memory_maintenance, soul_reflection"
    )
