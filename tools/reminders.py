"""Reminder scheduling with recurring support."""

import logging
from datetime import datetime

from memory.db import get_connection

logger = logging.getLogger(__name__)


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
        return (
            f"Invalid date format: '{remind_at}'. Use ISO format: 2026-02-27T18:00:00"
        )

    if not cron_val and dt <= datetime.now():
        return (
            f"Reminder date '{remind_at}' is in the past. Please specify a future date."
        )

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
        cursor = await db.execute(
            "SELECT text FROM reminders WHERE id = ?", (reminder_id,)
        )
        row = await cursor.fetchone()
        if not row:
            return f"Reminder #{reminder_id} not found"

        await db.execute("DELETE FROM reminders WHERE id = ?", (reminder_id,))
        await db.commit()
    finally:
        await db.close()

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
