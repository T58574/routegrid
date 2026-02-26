import asyncio
import logging

from memory.db import get_connection

logger = logging.getLogger(__name__)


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
        if list_name:
            if show_done:
                cursor = await db.execute(
                    "SELECT id, title, content, list_name, is_done, created_at FROM notes "
                    "WHERE list_name = ? ORDER BY is_done, id",
                    (list_name,),
                )
            else:
                cursor = await db.execute(
                    "SELECT id, title, content, list_name, is_done, created_at FROM notes "
                    "WHERE list_name = ? AND is_done = 0 ORDER BY id",
                    (list_name,),
                )
        else:
            if show_done:
                cursor = await db.execute(
                    "SELECT id, title, content, list_name, is_done, created_at FROM notes "
                    "ORDER BY is_done, id"
                )
            else:
                cursor = await db.execute(
                    "SELECT id, title, content, list_name, is_done, created_at FROM notes "
                    "WHERE is_done = 0 ORDER BY id"
                )

        rows = await cursor.fetchall()
        if not rows:
            filter_str = f" in list '{list_name}'" if list_name else ""
            return f"No notes found{filter_str}"

        lines = []
        header = f"Notes (list: {list_name})" if list_name else "All notes"
        lines.append(f"{header} ({len(rows)}):")

        for row in rows:
            note_id, title, content, lname, is_done, created = row
            status = "✅" if is_done else "⬜"
            content_preview = f" — {content[:50]}..." if content and len(content) > 50 else (f" — {content}" if content else "")
            list_tag = f" [{lname}]" if not list_name and lname != "default" else ""
            lines.append(f"  {status} #{note_id} {title}{content_preview}{list_tag}")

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

        status_text = "done ✅" if new_status else "not done ⬜"
        return f"Note #{note_id} ({title}) — {status_text}"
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


def get_tool_definitions() -> list[dict]:
    """Return tool definitions for registration."""
    return [
        {
            "name": "create_note",
            "description": (
                "Create a new note or TODO item. Notes can be organized into lists. "
                "Use list_name to group related notes together."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "Note title or TODO item text",
                    },
                    "content": {
                        "type": "string",
                        "description": "Optional detailed content",
                    },
                    "list_name": {
                        "type": "string",
                        "description": "List name for grouping (e.g. 'shopping', 'work', 'ideas')",
                    },
                },
                "required": ["title"],
            },
            "func": create_note,
        },
        {
            "name": "list_notes",
            "description": (
                "List all notes/TODO items. Optionally filter by list name. "
                "By default shows only incomplete items. Set show_done=true to include completed."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "list_name": {
                        "type": "string",
                        "description": "Filter by list name (empty for all lists)",
                    },
                    "show_done": {
                        "type": "boolean",
                        "description": "Include completed items (false by default)",
                    },
                },
                "required": [],
            },
            "func": list_notes,
        },
        {
            "name": "toggle_note",
            "description": "Toggle a note between done and not done status.",
            "parameters": {
                "type": "object",
                "properties": {
                    "note_id": {
                        "type": "integer",
                        "description": "Note ID to toggle",
                    },
                },
                "required": ["note_id"],
            },
            "func": toggle_note,
        },
        {
            "name": "delete_note",
            "description": "Delete a note by its ID.",
            "parameters": {
                "type": "object",
                "properties": {
                    "note_id": {
                        "type": "integer",
                        "description": "Note ID to delete",
                    },
                },
                "required": ["note_id"],
            },
            "func": delete_note,
        },
    ]
