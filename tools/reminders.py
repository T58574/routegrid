import asyncio
import logging
from datetime import datetime

from memory.db import get_connection

logger = logging.getLogger(__name__)

# These are set by configure_reminders() from main.py
_scheduler = None
_notifier = None
_orchestrator = None


def configure_reminders(scheduler, notifier=None, bot=None, user_id=None, orchestrator=None):
    """Set references needed for reminder execution. Called from main.py."""
    global _scheduler, _notifier, _orchestrator
    _scheduler = scheduler
    _notifier = notifier
    _orchestrator = orchestrator


async def _reminder_fire(reminder_id: int, text: str, action_mode: str, repeat_cron: str | None):
    """Called when a reminder triggers."""
    try:
        if action_mode == "execute" and _orchestrator:
            # Run text through LLM
            response = await _orchestrator.process_message(text)
            msg = f"🔔 Reminder #{reminder_id} (executed):\n{text}\n\nResult:\n{response}"
        else:
            msg = f"🔔 Reminder #{reminder_id}:\n{text}"

        if _notifier:
            await _notifier.send(msg)

        # Mark one-time reminders as done
        if not repeat_cron:
            db = await get_connection()
            try:
                await db.execute(
                    "UPDATE reminders SET is_done = 1 WHERE id = ?", (reminder_id,)
                )
                await db.commit()
            finally:
                await db.close()

    except Exception as e:
        logger.error(f"Reminder #{reminder_id} fire failed: {e}")


def _schedule_reminder(reminder_id: int, text: str, remind_at: str, repeat_cron: str | None, action_mode: str):
    """Add an APScheduler job for a reminder."""
    if not _scheduler:
        logger.warning("Scheduler not configured, cannot schedule reminder")
        return

    job_id = f"reminder_{reminder_id}"

    if repeat_cron:
        # Parse cron: "minute hour day month day_of_week"
        parts = repeat_cron.strip().split()
        if len(parts) == 5:
            _scheduler.add_job(
                _reminder_fire,
                "cron",
                id=job_id,
                minute=parts[0],
                hour=parts[1],
                day=parts[2],
                month=parts[3],
                day_of_week=parts[4],
                args=[reminder_id, text, action_mode, repeat_cron],
                replace_existing=True,
            )
    else:
        # One-time reminder
        try:
            dt = datetime.fromisoformat(remind_at)
            _scheduler.add_job(
                _reminder_fire,
                "date",
                id=job_id,
                run_date=dt,
                args=[reminder_id, text, action_mode, repeat_cron],
                replace_existing=True,
            )
        except ValueError:
            logger.error(f"Invalid remind_at format: {remind_at}")


async def load_active_reminders():
    """Load all active reminders from DB and schedule them. Called at startup."""
    db = await get_connection()
    try:
        cursor = await db.execute(
            "SELECT id, text, remind_at, repeat_cron, action_mode FROM reminders WHERE is_done = 0"
        )
        rows = await cursor.fetchall()
        count = 0
        for row in rows:
            rid, text, remind_at, repeat_cron, action_mode = row
            try:
                _schedule_reminder(rid, text, remind_at, repeat_cron, action_mode)
                count += 1
            except Exception as e:
                logger.warning(f"Failed to schedule reminder #{rid}: {e}")
        if count:
            logger.info(f"Loaded {count} active reminders")
    finally:
        await db.close()


async def create_reminder(
    text: str,
    remind_at: str,
    repeat_cron: str = "",
    action_mode: str = "notify",
) -> str:
    """Create a new reminder."""
    if action_mode not in ("notify", "execute"):
        return f"Invalid action_mode: '{action_mode}'. Allowed: notify, execute"

    cron_val = repeat_cron if repeat_cron else None

    # Validate cron format: must have exactly 5 fields
    if cron_val:
        cron_parts = cron_val.strip().split()
        if len(cron_parts) != 5:
            return f"Invalid cron format: '{cron_val}'. Need exactly 5 fields: minute hour day month day_of_week"

    # For cron reminders, remind_at is just a reference timestamp
    # For one-time reminders, it must be a valid future datetime
    try:
        dt = datetime.fromisoformat(remind_at)
    except ValueError:
        if cron_val:
            # Cron reminder — use current time as reference
            dt = datetime.now()
            remind_at = dt.isoformat()
        else:
            return f"Invalid date format: '{remind_at}'. Use ISO format: 2026-02-27T18:00:00"

    # For one-time reminders, check that the date is in the future
    if not cron_val and dt <= datetime.now():
        return f"Reminder date '{remind_at}' is in the past. Please specify a future date."

    db = await get_connection()
    try:
        cursor = await db.execute(
            "INSERT INTO reminders (text, remind_at, repeat_cron, action_mode) VALUES (?, ?, ?, ?)",
            (text, remind_at, cron_val, action_mode),
        )
        await db.commit()
        rid = cursor.lastrowid
    finally:
        await db.close()

    # Schedule the job
    try:
        _schedule_reminder(rid, text, remind_at, cron_val, action_mode)
    except Exception as e:
        return f"Reminder #{rid} created, but failed to schedule: {e}"

    mode_str = "with LLM execution" if action_mode == "execute" else "notification"
    if cron_val:
        return f"Reminder #{rid} created (recurring: {cron_val}, {mode_str}): {text}"

    dt_str = dt.strftime("%d.%m.%Y %H:%M")
    return f"Reminder #{rid} created for {dt_str} ({mode_str}): {text}"


async def list_reminders(include_done: bool = False) -> str:
    """List reminders."""
    db = await get_connection()
    try:
        if include_done:
            cursor = await db.execute(
                "SELECT id, text, remind_at, repeat_cron, action_mode, is_done, created_at "
                "FROM reminders ORDER BY is_done, remind_at"
            )
        else:
            cursor = await db.execute(
                "SELECT id, text, remind_at, repeat_cron, action_mode, is_done, created_at "
                "FROM reminders WHERE is_done = 0 ORDER BY remind_at"
            )

        rows = await cursor.fetchall()
        if not rows:
            return "No active reminders"

        lines = [f"Reminders ({len(rows)}):"]
        for row in rows:
            rid, text, remind_at, repeat_cron, action_mode, is_done, created = row
            status = "✅" if is_done else "⏰"
            mode = "🤖" if action_mode == "execute" else "🔔"

            try:
                dt = datetime.fromisoformat(remind_at)
                time_str = dt.strftime("%d.%m.%Y %H:%M")
            except ValueError:
                time_str = remind_at

            cron_str = f" (repeat: {repeat_cron})" if repeat_cron else ""
            lines.append(f"  {status} #{rid} {mode} [{time_str}]{cron_str} {text}")

        return "\n".join(lines)
    finally:
        await db.close()


async def delete_reminder(reminder_id: int) -> str:
    """Delete a reminder and remove its scheduled job."""
    db = await get_connection()
    try:
        cursor = await db.execute("SELECT text FROM reminders WHERE id = ?", (reminder_id,))
        row = await cursor.fetchone()
        if not row:
            return f"Reminder #{reminder_id} not found"

        await db.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
        await db.commit()
    finally:
        await db.close()

    # Remove scheduled job
    if _scheduler:
        job_id = f"reminder_{reminder_id}"
        try:
            _scheduler.remove_job(job_id)
        except Exception:
            pass

    return f"Reminder #{reminder_id} ({row[0]}) deleted"


def get_tool_definitions() -> list[dict]:
    """Return tool definitions for registration."""
    return [
        {
            "name": "create_reminder",
            "description": (
                "Create a reminder. One-time or repeating (cron). "
                "action_mode='notify' sends a text notification, 'execute' runs the text through LLM. "
                "For one-time: set remind_at to ISO datetime (e.g. '2026-02-27T18:00:00'). "
                "For repeating: set repeat_cron to cron pattern (e.g. '0 20 * * *' = daily at 20:00)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "Reminder text (what to remind about)",
                    },
                    "remind_at": {
                        "type": "string",
                        "description": "ISO datetime for the reminder (e.g. '2026-02-27T18:00:00')",
                    },
                    "repeat_cron": {
                        "type": "string",
                        "description": "Cron pattern for repeating reminders (e.g. '0 9 * * *' for daily at 9:00)",
                    },
                    "action_mode": {
                        "type": "string",
                        "enum": ["notify", "execute"],
                        "description": "'notify' for text notification, 'execute' to run through LLM",
                    },
                },
                "required": ["text", "remind_at"],
            },
            "func": create_reminder,
        },
        {
            "name": "list_reminders",
            "description": "List all active reminders. Set include_done=true to also show completed ones.",
            "parameters": {
                "type": "object",
                "properties": {
                    "include_done": {
                        "type": "boolean",
                        "description": "Include completed reminders (false by default)",
                    },
                },
                "required": [],
            },
            "func": list_reminders,
        },
        {
            "name": "delete_reminder",
            "description": "Delete a reminder by its ID and cancel the scheduled job.",
            "parameters": {
                "type": "object",
                "properties": {
                    "reminder_id": {
                        "type": "integer",
                        "description": "Reminder ID to delete",
                    },
                },
                "required": ["reminder_id"],
            },
            "func": delete_reminder,
        },
    ]
