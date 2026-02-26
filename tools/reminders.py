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
            safe_text = f"[Scheduled reminder] {text}"
            response = await _orchestrator.process_message(safe_text)
            msg = f"Reminder #{reminder_id} (executed):\n{text}\n\nResult:\n{response}"
        else:
            msg = f"Reminder #{reminder_id}:\n{text}"

        if _notifier:
            await _notifier.send(msg)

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


# --- Individual functions (used by web_server.py directly) ---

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

    if cron_val:
        cron_parts = cron_val.strip().split()
        if len(cron_parts) != 5:
            return f"Invalid cron format: '{cron_val}'. Need exactly 5 fields: minute hour day month day_of_week"

    try:
        dt = datetime.fromisoformat(remind_at)
    except ValueError:
        return f"Invalid date format: '{remind_at}'. Use ISO format: 2026-02-27T18:00:00"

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
            status = "done" if is_done else "active"
            mode = "exec" if action_mode == "execute" else "notify"

            try:
                dt = datetime.fromisoformat(remind_at)
                time_str = dt.strftime("%d.%m.%Y %H:%M")
            except ValueError:
                time_str = remind_at

            cron_str = f" (repeat: {repeat_cron})" if repeat_cron else ""
            lines.append(f"  [{status}] #{rid} [{mode}] {time_str}{cron_str} {text}")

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

    if _scheduler:
        job_id = f"reminder_{reminder_id}"
        try:
            _scheduler.remove_job(job_id)
        except Exception:
            pass

    return f"Reminder #{reminder_id} ({row[0]}) deleted"


# --- Unified tool dispatcher ---

async def reminders(
    action: str,
    text: str = "",
    remind_at: str = "",
    repeat_cron: str = "",
    action_mode: str = "notify",
    reminder_id: int = 0,
    include_done: bool = False,
) -> str:
    """Unified reminders tool -- create, list, or delete reminders."""
    if action == "create":
        if not text:
            return "Error: 'text' is required for action='create'"
        if not remind_at:
            return "Error: 'remind_at' is required for action='create'"
        return await create_reminder(text, remind_at, repeat_cron, action_mode)

    if action == "list":
        return await list_reminders(include_done)

    if action == "delete":
        if not reminder_id:
            return "Error: 'reminder_id' is required for action='delete'"
        return await delete_reminder(reminder_id)

    return f"Unknown action '{action}'. Use: create, list, delete"


def get_tool_definitions() -> list[dict]:
    """Return tool definitions for registration."""
    return [
        {
            "name": "reminders",
            "description": (
                "Manage reminders. Actions:\n"
                "- create: Set a reminder (requires text + remind_at in ISO format, optional repeat_cron, action_mode)\n"
                "- list: List active reminders (optional include_done=true)\n"
                "- delete: Delete a reminder (requires reminder_id)\n"
                "action_mode: 'notify' sends notification, 'execute' runs text through LLM."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["create", "list", "delete"],
                        "description": "Action to perform",
                    },
                    "text": {
                        "type": "string",
                        "description": "Reminder text (for create)",
                    },
                    "remind_at": {
                        "type": "string",
                        "description": "ISO datetime (for create, e.g. '2026-02-27T18:00:00')",
                    },
                    "repeat_cron": {
                        "type": "string",
                        "description": "Cron pattern for repeating (for create, e.g. '0 9 * * *')",
                    },
                    "action_mode": {
                        "type": "string",
                        "enum": ["notify", "execute"],
                        "description": "'notify' for text notification, 'execute' to run through LLM (for create)",
                    },
                    "reminder_id": {
                        "type": "integer",
                        "description": "Reminder ID (for delete)",
                    },
                    "include_done": {
                        "type": "boolean",
                        "description": "Include completed reminders (for list)",
                    },
                },
                "required": ["action"],
            },
            "func": reminders,
        },
    ]
