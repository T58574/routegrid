"""SQLite storage backend using aiosqlite with FTS5 search."""

import json
import logging
import os

import aiosqlite

from memory.storage.base import StorageBackend

logger = logging.getLogger(__name__)

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "data", "nexus.db")


class SQLiteBackend(StorageBackend):
    """Local SQLite backend with FTS5 full-text search."""

    def __init__(self):
        self._initialized = False

    async def _get_conn(self) -> aiosqlite.Connection:
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        db = await aiosqlite.connect(DB_PATH)
        await db.execute("PRAGMA journal_mode=WAL")
        await db.execute("PRAGMA foreign_keys=ON")
        return db

    async def initialize(self) -> None:
        if self._initialized:
            return
        db = await self._get_conn()
        try:
            await db.executescript("""
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    content TEXT NOT NULL,
                    category TEXT DEFAULT 'general',
                    importance INTEGER DEFAULT 5,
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
            await db.commit()
            self._initialized = True
            logger.info("SQLite backend initialized")
        finally:
            await db.close()

    # ── Memories ──

    async def save_memory(self, content: str, category: str = "general", importance: int = 5) -> int:
        db = await self._get_conn()
        try:
            cursor = await db.execute(
                "INSERT INTO memories (content, category, importance) VALUES (?, ?, ?)",
                (content, category, importance),
            )
            await db.commit()
            return cursor.lastrowid
        finally:
            await db.close()

    async def search_memories(self, query: str, limit: int = 5) -> list[dict]:
        db = await self._get_conn()
        try:
            try:
                cursor = await db.execute(
                    """
                    SELECT m.id, m.content, m.category, m.importance, m.created_at
                    FROM memories m
                    JOIN memories_fts fts ON m.id = fts.rowid
                    WHERE memories_fts MATCH ?
                    ORDER BY m.importance DESC, m.created_at DESC
                    LIMIT ?
                    """,
                    (query, limit),
                )
            except Exception:
                # FTS match can fail on special characters, fall back to LIKE
                cursor = await db.execute(
                    "SELECT id, content, category, importance, created_at FROM memories "
                    "WHERE content LIKE ? ORDER BY importance DESC LIMIT ?",
                    (f"%{query}%", limit),
                )
            rows = await cursor.fetchall()
            return [
                {"id": r[0], "content": r[1], "category": r[2], "importance": r[3], "created_at": r[4]}
                for r in rows
            ]
        finally:
            await db.close()

    async def delete_memory(self, memory_id: int) -> bool:
        db = await self._get_conn()
        try:
            cursor = await db.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            await db.commit()
            return cursor.rowcount > 0
        finally:
            await db.close()

    # ── Conversations ──

    async def save_message(self, role: str, content: str, session_id: str = "default") -> None:
        db = await self._get_conn()
        try:
            await db.execute(
                "INSERT INTO conversations (role, content, session_id) VALUES (?, ?, ?)",
                (role, content, session_id),
            )
            await db.commit()
        finally:
            await db.close()

    async def get_recent_messages(self, n: int = 20, session_id: str = "default") -> list[dict]:
        db = await self._get_conn()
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
        db = await self._get_conn()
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
        db = await self._get_conn()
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
        db = await self._get_conn()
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
        db = await self._get_conn()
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
        db = await self._get_conn()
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
