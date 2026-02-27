import json
import uuid
import logging
from memory.db import get_connection, _db_lock
from providers.base import TaskType, Message

logger = logging.getLogger(__name__)


class SessionManager:
    def __init__(self, db_factory=get_connection):
        self._db_factory = db_factory

    async def create_session(self) -> str:
        session_id = uuid.uuid4().hex[:12]
        async with _db_lock:
            db = await self._db_factory()
            try:
                await db.execute(
                    "INSERT INTO sessions (id) VALUES (?)",
                    (session_id,),
                )
                await db.commit()
            finally:
                await db.close()
        return session_id

    async def get_sessions(self, limit: int = 50) -> list[dict]:
        async with _db_lock:
            db = await self._db_factory()
            try:
                cursor = await db.execute(
                    "SELECT s.id, s.name, s.created_at, s.last_active, s.message_count, "
                    "(SELECT content FROM session_messages WHERE session_id = s.id AND role = 'user' ORDER BY id ASC LIMIT 1) as first_message "
                    "FROM sessions s ORDER BY s.last_active DESC LIMIT ?",
                    (limit,),
                )
                rows = await cursor.fetchall()
                return [
                    {
                        "id": row[0],
                        "name": row[1],
                        "created_at": row[2],
                        "last_active": row[3],
                        "message_count": row[4],
                        "first_message": (row[5] or "")[:120] if row[5] else None,
                    }
                    for row in rows
                ]
            finally:
                await db.close()

    async def search_sessions(self, query: str, limit: int = 50) -> list[dict]:
        async with _db_lock:
            db = await self._db_factory()
            try:
                cursor = await db.execute(
                    "SELECT DISTINCT s.id, s.name, s.created_at, s.last_active, s.message_count, "
                    "(SELECT content FROM session_messages WHERE session_id = s.id AND role='user' ORDER BY id LIMIT 1) as first_message "
                    "FROM sessions s "
                    "LEFT JOIN session_messages sm ON sm.session_id = s.id "
                    "WHERE s.name LIKE ? OR sm.content LIKE ? "
                    "ORDER BY s.last_active DESC LIMIT ?",
                    (f"%{query}%", f"%{query}%", limit),
                )
                rows = await cursor.fetchall()
                return [
                    {
                        "id": row[0],
                        "name": row[1],
                        "created_at": row[2],
                        "last_active": row[3],
                        "message_count": row[4],
                        "first_message": (row[5] or "")[:120] if row[5] else None,
                    }
                    for row in rows
                ]
            finally:
                await db.close()

    async def get_session(self, session_id: str) -> dict | None:
        async with _db_lock:
            db = await self._db_factory()
            try:
                cursor = await db.execute(
                    "SELECT id, name, created_at, last_active, message_count "
                    "FROM sessions WHERE id = ?",
                    (session_id,),
                )
                row = await cursor.fetchone()
                if row is None:
                    return None
                return {
                    "id": row[0],
                    "name": row[1],
                    "created_at": row[2],
                    "last_active": row[3],
                    "message_count": row[4],
                }
            finally:
                await db.close()

    async def get_messages(self, session_id: str, limit: int = 100) -> list[dict]:
        async with _db_lock:
            db = await self._db_factory()
            try:
                cursor = await db.execute(
                    "SELECT id, session_id, role, content, metadata, created_at "
                    "FROM session_messages WHERE session_id = ? "
                    "ORDER BY id ASC LIMIT ?",
                    (session_id, limit),
                )
                rows = await cursor.fetchall()
                return [
                    {
                        "id": row[0],
                        "session_id": row[1],
                        "role": row[2],
                        "content": row[3],
                        "metadata": json.loads(row[4] or "{}"),
                        "created_at": row[5],
                    }
                    for row in rows
                ]
            finally:
                await db.close()

    async def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        metadata: dict | None = None,
    ) -> None:
        metadata_str = json.dumps(metadata or {})
        async with _db_lock:
            db = await self._db_factory()
            try:
                await db.execute(
                    "INSERT INTO session_messages (session_id, role, content, metadata) "
                    "VALUES (?, ?, ?, ?)",
                    (session_id, role, content, metadata_str),
                )
                await db.execute(
                    "UPDATE sessions SET last_active = CURRENT_TIMESTAMP, "
                    "message_count = message_count + 1 WHERE id = ?",
                    (session_id,),
                )
                await db.commit()
            finally:
                await db.close()

    async def rename_session(self, session_id: str, name: str) -> None:
        async with _db_lock:
            db = await self._db_factory()
            try:
                await db.execute(
                    "UPDATE sessions SET name = ? WHERE id = ?",
                    (name, session_id),
                )
                await db.commit()
            finally:
                await db.close()

    async def delete_session(self, session_id: str) -> None:
        async with _db_lock:
            db = await self._db_factory()
            try:
                await db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
                await db.commit()
            finally:
                await db.close()

    async def generate_session_name(self, text: str, router) -> str:
        try:
            result = router.select_provider(TaskType.CHAT, prefer_light=True)
            if result is None:
                logger.warning("No provider available for session name generation")
                return ""
            provider, model = result
            messages = [
                Message(
                    role="user",
                    content=f"Generate a short 2-4 word session name in Russian for this conversation: {text[:200]}. Return ONLY the name, nothing else.",
                )
            ]
            result = await provider.complete(messages=messages, model=model)
            return result.content.strip()
        except Exception as e:
            logger.warning(f"Failed to generate session name: {e}")
            return ""
