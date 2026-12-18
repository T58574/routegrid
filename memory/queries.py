"""Database query functions — CRUD operations for conversations, entities, cleanup."""

import logging

from memory.db import get_connection, _db_lock

logger = logging.getLogger(__name__)


async def save_message(role: str, content: str, session_id: str = "default") -> None:
    """Save a single message to the conversations table."""
    async with _db_lock:
        db = await get_connection()
        try:
            await db.execute(
                "INSERT INTO conversations (role, content, session_id) VALUES (?, ?, ?)",
                (role, content, session_id),
            )
            await db.commit()
        finally:
            await db.close()


async def get_recent_messages(n: int = 20, session_id: str = "default") -> list[dict]:
    """Get the N most recent messages for a session, ordered oldest-first."""
    # Read-only: no lock needed (WAL mode supports concurrent reads)
    db = await get_connection()
    try:
        cursor = await db.execute(
            "SELECT role, content, created_at FROM conversations "
            "WHERE session_id = ? ORDER BY id DESC LIMIT ?",
            (session_id, n),
        )
        rows = await cursor.fetchall()
        return [
            {"role": row[0], "content": row[1], "created_at": row[2]}
            for row in reversed(rows)
        ]
    finally:
        await db.close()


async def clear_session(session_id: str = "default") -> int:
    """Delete all messages for a session. Returns count of deleted rows."""
    async with _db_lock:
        db = await get_connection()
        try:
            cursor = await db.execute(
                "DELETE FROM conversations WHERE session_id = ?", (session_id,)
            )
            await db.commit()
            return cursor.rowcount
        finally:
            await db.close()


async def add_entity_link(
    source_type: str,
    source_id: str,
    target_type: str,
    target_id: str,
    link_type: str,
    weight: float = 1.0,
):
    async with _db_lock:
        db = await get_connection()
        try:
            await db.execute(
                "INSERT OR IGNORE INTO entity_links (source_type,source_id,target_type,target_id,link_type,weight) VALUES (?,?,?,?,?,?)",
                (source_type, source_id, target_type, target_id, link_type, weight),
            )
            await db.commit()
        finally:
            await db.close()


async def get_graph_data() -> list[dict]:
    # Read-only: no lock needed (WAL mode supports concurrent reads)
    db = await get_connection()
    try:
        cursor = await db.execute(
            "SELECT source_type,source_id,target_type,target_id,link_type,weight FROM entity_links"
        )
        rows = await cursor.fetchall()
        keys = (
            "source_type",
            "source_id",
            "target_type",
            "target_id",
            "link_type",
            "weight",
        )
        return [dict(zip(keys, row)) for row in rows]
    finally:
        await db.close()


async def get_node_links(node_type: str, node_id: str) -> list[dict]:
    # Read-only: no lock needed (WAL mode supports concurrent reads)
    db = await get_connection()
    try:
        cursor = await db.execute(
            """SELECT source_type,source_id,target_type,target_id,link_type,weight FROM entity_links
               WHERE (source_type=? AND source_id=?) OR (target_type=? AND target_id=?)""",
            (node_type, node_id, node_type, node_id),
        )
        rows = await cursor.fetchall()
        keys = (
            "source_type",
            "source_id",
            "target_type",
            "target_id",
            "link_type",
            "weight",
        )
        return [dict(zip(keys, row)) for row in rows]
    finally:
        await db.close()


async def delete_session_links(session_id: str):
    async with _db_lock:
        db = await get_connection()
        try:
            await db.execute(
                "DELETE FROM entity_links WHERE (source_type='session' AND source_id=?) OR (target_type='session' AND target_id=?)",
                (session_id, session_id),
            )
            await db.commit()
        finally:
            await db.close()


async def cleanup_old_data(
    days_conversations: int = 90, days_content: int = 30, days_timeline: int = 60
) -> dict:
    """Archive old data to keep the database lean. Returns counts of deleted rows."""
    async with _db_lock:
        db = await get_connection()
        try:
            counts = {}

            cur = await db.execute(
                "DELETE FROM session_messages WHERE session_id IN "
                "(SELECT id FROM sessions WHERE created_at < datetime('now', ?))",
                (f"-{days_conversations} days",),
            )
            counts["session_messages"] = cur.rowcount

            cur = await db.execute(
                "DELETE FROM content_items WHERE created_at < datetime('now', ?)",
                (f"-{days_content} days",),
            )
            counts["content_items"] = cur.rowcount

            cur = await db.execute(
                "DELETE FROM activity_log WHERE created_at < datetime('now', ?)",
                (f"-{days_timeline} days",),
            )
            counts["activity_log"] = cur.rowcount

            cur = await db.execute(
                "DELETE FROM token_usage WHERE created_at < datetime('now', ?)",
                (f"-{days_conversations} days",),
            )
            counts["token_usage"] = cur.rowcount

            cur = await db.execute(
                "DELETE FROM llm_calls WHERE created_at < datetime('now', ?)",
                (f"-{days_timeline} days",),
            )
            counts["llm_calls"] = cur.rowcount

            await db.commit()
            total = sum(counts.values())
            if total > 0:
                logger.info("Cleaned up %d old rows: %s", total, counts)
            return counts
        finally:
            await db.close()
