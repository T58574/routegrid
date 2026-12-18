"""SQLite storage backend using aiosqlite with FTS5 search.

Uses the shared connection pool from memory.db — no separate DB path or lock.
"""

import json
import logging
import time
from functools import wraps
from typing import Callable, Any

from memory.db import get_connection
from memory.storage.base import StorageBackend

logger = logging.getLogger("memory.db")


def log_db_operation(func: Callable) -> Callable:
    """Decorator to log database operations with timing and error handling."""
    @wraps(func)
    async def wrapper(*args, **kwargs) -> Any:
        start_time = time.perf_counter()
        operation_name = func.__name__
        
        try:
            result = await func(*args, **kwargs)
            elapsed = time.perf_counter() - start_time
            
            if elapsed > 0.1:  # 100ms threshold for warning
                logger.warning(
                    f"Slow query ({elapsed:.3f}s): {operation_name}"
                )
            
            return result
        except Exception as e:
            logger.error(
                f"Failed to execute {operation_name}: {str(e)}",
                exc_info=True
            )
            raise
    
    return wrapper

# Default TTL for memories (days). 0 = no expiry.
DEFAULT_TTL_DAYS = 0


class SQLiteBackend(StorageBackend):
    """Local SQLite backend with FTS5 full-text search, TTL, and eviction."""

    def __init__(self):
        self._initialized = False

    async def initialize(self) -> None:
        if self._initialized:
            return
        db = await get_connection()
        try:
            await db.executescript("""
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content TEXT NOT NULL,
                    category TEXT DEFAULT 'general',
                    importance INTEGER DEFAULT 5,
                    access_count INTEGER DEFAULT 0,
                    last_accessed TIMESTAMP DEFAULT NULL,
                    ttl_days INTEGER DEFAULT 0,
                    pinned INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS conversations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    session_id TEXT DEFAULT 'default',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS summaries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT DEFAULT 'default',
                    summary TEXT NOT NULL,
                    message_range TEXT DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS user_preferences (
                    user_id TEXT PRIMARY KEY DEFAULT 'default',
                    preferences TEXT DEFAULT '{}',
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );

                CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                    content,
                    category,
                    content='memories',
                    content_rowid='id'
                );

                CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
                    INSERT INTO memories_fts(rowid, content, category) VALUES (new.id, new.content, new.category);
                END;

                CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
                    INSERT INTO memories_fts(memories_fts, rowid, content, category) VALUES('delete', old.id, old.content, old.category);
                END;

                CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
                    INSERT INTO memories_fts(memories_fts, rowid, content, category) VALUES('delete', old.id, old.content, old.category);
                    INSERT INTO memories_fts(rowid, content, category) VALUES (new.id, new.content, new.category);
                END;
            """)
            # Add columns if missing (safe for existing DBs)
            for col, typedef in [
                ("access_count", "INTEGER DEFAULT 0"),
                ("last_accessed", "TIMESTAMP DEFAULT NULL"),
                ("ttl_days", "INTEGER DEFAULT 0"),
                ("pinned", "INTEGER DEFAULT 0"),
            ]:
                try:
                    await db.execute(f"ALTER TABLE memories ADD COLUMN {col} {typedef}")
                except Exception:
                    pass  # Column already exists

            await db.commit()
            self._initialized = True
            logger.info("SQLite backend initialized")
        finally:
            await db.close()

    # ── Memories ──

    async def save_memory(self, content: str, category: str = "general",
                          importance: int = 5, ttl_days: int = 0) -> int:
        db = await get_connection()
        try:
            cursor = await db.execute(
                "INSERT INTO memories (content, category, importance, ttl_days) VALUES (?, ?, ?, ?)",
                (content, category, importance, ttl_days or DEFAULT_TTL_DAYS),
            )
            await db.commit()
            return cursor.lastrowid
        finally:
            await db.close()

    async def search_memories(self, query: str, limit: int = 5) -> list[dict]:
        """FTS5 search. Automatically skips expired (TTL) memories and bumps access count."""
        db = await get_connection()
        try:
            # Filter out expired memories: ttl_days > 0 AND created_at + ttl older than now
            ttl_filter = (
                "AND (m.pinned = 1 OR m.ttl_days = 0 "
                "OR datetime(m.created_at, '+' || m.ttl_days || ' days') > datetime('now'))"
            )
            try:
                cursor = await db.execute(
                    f"""
                    SELECT m.id, m.content, m.category, m.importance, m.created_at,
                           m.access_count, m.pinned
                    FROM memories m
                    JOIN memories_fts fts ON m.id = fts.rowid
                    WHERE memories_fts MATCH ?
                    {ttl_filter}
                    ORDER BY m.importance DESC, m.access_count DESC, m.created_at DESC
                    LIMIT ?
                    """,
                    (query, limit),
                )
            except Exception:
                # FTS match can fail on special characters, fall back to LIKE
                cursor = await db.execute(
                    f"SELECT id, content, category, importance, created_at, access_count, pinned "
                    f"FROM memories WHERE content LIKE ? {ttl_filter.replace('m.', '')} "
                    f"ORDER BY importance DESC LIMIT ?",
                    (f"%{query}%", limit),
                )
            rows = await cursor.fetchall()

            # Bump access counts for returned results
            ids = [r[0] for r in rows]
            if ids:
                placeholders = ",".join("?" for _ in ids)
                await db.execute(
                    f"UPDATE memories SET access_count = access_count + 1, "
                    f"last_accessed = datetime('now') WHERE id IN ({placeholders})",
                    ids,
                )
                await db.commit()

            return [
                {
                    "id": r[0], "content": r[1], "category": r[2],
                    "importance": r[3], "created_at": r[4],
                    "access_count": r[5], "pinned": r[6],
                }
                for r in rows
            ]
        finally:
            await db.close()

    async def delete_memory(self, memory_id: int) -> bool:
        db = await get_connection()
        try:
            cursor = await db.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            await db.commit()
            return cursor.rowcount > 0
        finally:
            await db.close()

    async def evict_expired(self) -> int:
        """Delete memories past their TTL (but never pinned ones). Returns count deleted."""
        db = await get_connection()
        try:
            cursor = await db.execute(
                "DELETE FROM memories WHERE pinned = 0 AND ttl_days > 0 "
                "AND datetime(created_at, '+' || ttl_days || ' days') <= datetime('now')"
            )
            await db.commit()
            return cursor.rowcount
        finally:
            await db.close()

    async def evict_lfu(self, keep: int = 500) -> int:
        """Evict least-frequently-used memories beyond `keep` count.

        Never evicts pinned memories. Uses access_count as the LFU metric.
        """
        db = await get_connection()
        try:
            cursor = await db.execute("SELECT COUNT(*) FROM memories")
            total = (await cursor.fetchone())[0]
            if total <= keep:
                return 0

            # Delete least accessed, unpinned memories
            to_delete = total - keep
            cursor = await db.execute(
                "DELETE FROM memories WHERE id IN ("
                "  SELECT id FROM memories WHERE pinned = 0 "
                "  ORDER BY access_count ASC, importance ASC, created_at ASC "
                "  LIMIT ?"
                ")",
                (to_delete,),
            )
            await db.commit()
            return cursor.rowcount
        finally:
            await db.close()

    async def get_stats(self) -> dict:
        """Return storage statistics for observability."""
        db = await get_connection()
        try:
            stats = {}
            cursor = await db.execute("SELECT COUNT(*), COALESCE(SUM(LENGTH(content)), 0) FROM memories")
            row = await cursor.fetchone()
            stats["memories_total"] = row[0]
            stats["memories_size_bytes"] = row[1]

            cursor = await db.execute("SELECT COUNT(*) FROM memories WHERE pinned = 1")
            stats["memories_pinned"] = (await cursor.fetchone())[0]

            cursor = await db.execute(
                "SELECT COUNT(*) FROM memories WHERE ttl_days > 0 "
                "AND datetime(created_at, '+' || ttl_days || ' days') <= datetime('now') AND pinned = 0"
            )
            stats["memories_expired"] = (await cursor.fetchone())[0]

            cursor = await db.execute("SELECT COUNT(*) FROM conversations")
            stats["conversations_total"] = (await cursor.fetchone())[0]

            cursor = await db.execute("SELECT COUNT(*) FROM summaries")
            stats["summaries_total"] = (await cursor.fetchone())[0]

            return stats
        finally:
            await db.close()

    # ── Conversations ──

    async def save_message(self, role: str, content: str, session_id: str = "default") -> None:
        db = await get_connection()
        try:
            await db.execute(
                "INSERT INTO conversations (role, content, session_id) VALUES (?, ?, ?)",
                (role, content, session_id),
            )
            await db.commit()
        finally:
            await db.close()

    async def get_recent_messages(self, n: int = 20, session_id: str = "default") -> list[dict]:
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT role, content, created_at FROM conversations "
                "WHERE session_id = ? ORDER BY id DESC LIMIT ?",
                (session_id, n),
            )
            rows = await cursor.fetchall()
            return [
                {"role": r[0], "content": r[1], "created_at": r[2]}
                for r in reversed(rows)
            ]
        finally:
            await db.close()

    async def clear_session(self, session_id: str = "default") -> int:
        db = await get_connection()
        try:
            cursor = await db.execute(
                "DELETE FROM conversations WHERE session_id = ?", (session_id,)
            )
            await db.commit()
            return cursor.rowcount
        finally:
            await db.close()

    # ── Summaries ──

    async def save_summary(self, session_id: str, summary: str, msg_range: str = "") -> int:
        db = await get_connection()
        try:
            cursor = await db.execute(
                "INSERT INTO summaries (session_id, summary, message_range) VALUES (?, ?, ?)",
                (session_id, summary, msg_range),
            )
            await db.commit()
            return cursor.lastrowid
        finally:
            await db.close()

    async def get_summaries(self, session_id: str = "default", limit: int = 5) -> list[dict]:
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT id, session_id, summary, message_range, created_at FROM summaries "
                "WHERE session_id = ? ORDER BY id DESC LIMIT ?",
                (session_id, limit),
            )
            rows = await cursor.fetchall()
            return [
                {"id": r[0], "session_id": r[1], "summary": r[2], "message_range": r[3], "created_at": r[4]}
                for r in reversed(rows)
            ]
        finally:
            await db.close()

    # ── Preferences ──

    async def get_preferences(self) -> dict:
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT preferences FROM user_preferences WHERE user_id = 'default'"
            )
            row = await cursor.fetchone()
            if row:
                return json.loads(row[0])
            return {}
        finally:
            await db.close()

    async def update_preferences(self, prefs: dict) -> None:
        db = await get_connection()
        try:
            # Merge with existing
            cursor = await db.execute(
                "SELECT preferences FROM user_preferences WHERE user_id = 'default'"
            )
            row = await cursor.fetchone()
            existing = json.loads(row[0]) if row else {}
            existing.update(prefs)
            merged = json.dumps(existing, ensure_ascii=False)

            await db.execute(
                "INSERT INTO user_preferences (user_id, preferences, updated_at) VALUES ('default', ?, CURRENT_TIMESTAMP) "
                "ON CONFLICT(user_id) DO UPDATE SET preferences = ?, updated_at = CURRENT_TIMESTAMP",
                (merged, merged),
            )
            await db.commit()
        finally:
            await db.close()
