"""Notes CRUD — create, update, toggle, archive, delete notes."""

import logging
from datetime import datetime

from memory.db import get_connection

logger = logging.getLogger(__name__)


# --- Individual functions (used by web_server.py directly) ---

async def create_note(title: str, content: str = "", list_name: str = "default") -> str:
    """Create a new note/TODO item."""
    db = await get_connection()
    try:
        cursor = await db.execute(
            "INSERT INTO notes (title, content, list_name) VALUES (?, ?, ?)",
            (title, content, list_name),
        )
        await db.commit()
        note_id = cursor.lastrowid
        list_str = f" (list: {list_name})" if list_name != "default" else ""
        return f"Note #{note_id} created: {title}{list_str}"
    finally:
        await db.close()


async def list_notes(list_name: str = "", show_done: bool = False) -> str:
    """List notes/TODO items."""
    db = await get_connection()
    try:
        query = "SELECT id, title, content, list_name, is_done, created_at FROM notes"
        conditions = []
        params = []
        if list_name:
            conditions.append("list_name = ?")
            params.append(list_name)
        if not show_done:
            conditions.append("is_done = 0")
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY is_done, id" if show_done else " ORDER BY id"
        cursor = await db.execute(query, params)

        rows = await cursor.fetchall()
        if not rows:
            filter_str = f" in list '{list_name}'" if list_name else ""
            return f"No notes found{filter_str}"

        lines = []
        header = f"Notes (list: {list_name})" if list_name else "All notes"
        lines.append(f"{header} ({len(rows)}):")

        for row in rows:
            note_id, title, content, lname, is_done, created = row
            status = "done" if is_done else "todo"
            content_preview = f" -- {content[:50]}..." if content and len(content) > 50 else (f" -- {content}" if content else "")
            list_tag = f" [{lname}]" if not list_name and lname != "default" else ""
            lines.append(f"  [{status}] #{note_id} {title}{content_preview}{list_tag}")

        return "\n".join(lines)
    finally:
        await db.close()


async def toggle_note(note_id: int) -> str:
    """Toggle a note's done/undone status."""
    db = await get_connection()
    try:
        cursor = await db.execute("SELECT title, is_done FROM notes WHERE id = ?", (note_id,))
        row = await cursor.fetchone()
        if not row:
            return f"Note #{note_id} not found"

        title, is_done = row
        new_status = 0 if is_done else 1
        await db.execute(
            "UPDATE notes SET is_done = ?, updated_at = datetime('now', 'localtime') WHERE id = ?",
            (new_status, note_id),
        )
        await db.commit()

        status_text = "done" if new_status else "not done"
        return f"Note #{note_id} ({title}) marked as {status_text}"
    finally:
        await db.close()


async def update_note(note_id: int, title: str = "", content: str = "") -> str:
    """Update a note's title and/or content."""
    db = await get_connection()
    try:
        cursor = await db.execute("SELECT id FROM notes WHERE id = ?", (note_id,))
        if not await cursor.fetchone():
            return f"Note #{note_id} not found"

        updates = []
        params = []
        if title:
            updates.append("title = ?")
            params.append(title)
        updates.append("content = ?")
        params.append(content)
        updates.append("updated_at = ?")
        params.append(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        params.append(note_id)

        await db.execute(
            f"UPDATE notes SET {', '.join(updates)} WHERE id = ?",
            params,
        )
        await db.commit()
        return f"Note #{note_id} updated"
    finally:
        await db.close()


async def archive_note(note_id: int) -> str:
    """Archive a note (set is_done=1)."""
    db = await get_connection()
    try:
        cursor = await db.execute("SELECT title, is_done FROM notes WHERE id = ?", (note_id,))
        row = await cursor.fetchone()
        if not row:
            return f"Note #{note_id} not found"

        new_status = 0 if row[1] else 1
        await db.execute(
            "UPDATE notes SET is_done = ?, updated_at = datetime('now', 'localtime') WHERE id = ?",
            (new_status, note_id),
        )
        await db.commit()
        action = "archived" if new_status else "unarchived"
        return f"Note #{note_id} ({row[0]}) {action}"
    finally:
        await db.close()


async def delete_note(note_id: int) -> str:
    """Delete a note."""
    db = await get_connection()
    try:
        cursor = await db.execute("SELECT title FROM notes WHERE id = ?", (note_id,))
        row = await cursor.fetchone()
        if not row:
            return f"Note #{note_id} not found"

        await db.execute("DELETE FROM notes WHERE id = ?", (note_id,))
        await db.commit()
        return f"Note #{note_id} ({row[0]}) deleted"
    finally:
        await db.close()


# --- Unified tool dispatcher ---

async def notes(
    action: str,
    title: str = "",
    content: str = "",
    list_name: str = "",
    note_id: int = 0,
    show_done: bool = False,
) -> str:
    """Unified notes tool -- create, list, toggle, or delete notes."""
    if action == "create":
        if not title:
            return "Error: 'title' is required for action='create'"
        return await create_note(title, content, list_name or "default")

    if action == "list":
        return await list_notes(list_name, show_done)

    if action == "toggle":
        if not note_id:
            return "Error: 'note_id' is required for action='toggle'"
        return await toggle_note(note_id)

    if action == "delete":
        if not note_id:
            return "Error: 'note_id' is required for action='delete'"
        return await delete_note(note_id)

    return f"Unknown action '{action}'. Use: create, list, toggle, delete"


def get_tool_definitions() -> list[dict]:
    """Return tool definitions for registration."""
    return [
        {
            "name": "notes",
            "description": (
                "Manage notes and TODO items. Actions:\n"
                "- create: Create a note (requires title, optional content and list_name)\n"
                "- list: List notes (optional list_name filter, show_done=true to include completed)\n"
                "- toggle: Toggle done/undone (requires note_id)\n"
                "- delete: Delete a note (requires note_id)"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["create", "list", "toggle", "delete"],
                        "description": "Action to perform",
                    },
                    "title": {
                        "type": "string",
                        "description": "Note title (for create)",
                    },
                    "content": {
                        "type": "string",
                        "description": "Detailed note content (for create)",
                    },
                    "list_name": {
                        "type": "string",
                        "description": "List name for grouping (for create/list, e.g. 'shopping', 'work')",
                    },
                    "note_id": {
                        "type": "integer",
                        "description": "Note ID (for toggle/delete)",
                    },
                    "show_done": {
                        "type": "boolean",
                        "description": "Include completed notes in list (for list)",
                    },
                },
                "required": ["action"],
            },
            "func": notes,
        },
    ]
