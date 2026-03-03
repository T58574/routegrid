import asyncio
import json
import logging
import uuid

from gamification.session_achievements import SessionAchievementsService
from memory.db import _db_lock, get_connection
from providers.base import Message, TaskType

logger = logging.getLogger(__name__)


class SessionManager:
    def __init__(
        self,
        db_factory=get_connection,
        achievements_service: SessionAchievementsService | None = None,
    ):
        self._db_factory = db_factory
        self._achievements_service = (
            achievements_service or SessionAchievementsService(db_factory)
        )
        self._achievement_tasks: dict[str, asyncio.Task] = {}
        self._achievement_pending: set[str] = set()

    def get_achievements_service(self) -> SessionAchievementsService:
        return self._achievements_service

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
        try:
            self._schedule_achievement_refresh(session_id)
        except Exception as exc:
            logger.warning(
                "Session achievements refresh scheduling failed for %s: %s",
                session_id,
                exc,
            )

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
        task = self._achievement_tasks.pop(session_id, None)
        if task and not task.done():
            task.cancel()
        self._achievement_pending.discard(session_id)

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

    def _schedule_achievement_refresh(self, session_id: str) -> None:
        running = self._achievement_tasks.get(session_id)
        if running is not None and not running.done():
            self._achievement_pending.add(session_id)
            return

        async def _runner() -> None:
            try:
                while True:
                    await self._achievements_service.recalculate_session(session_id)
                    if session_id not in self._achievement_pending:
                        break
                    self._achievement_pending.discard(session_id)
                    await asyncio.sleep(0)
            except Exception as exc:
                logger.debug(
                    "Session achievements refresh skipped for %s: %s",
                    session_id,
                    exc,
                )
            finally:
                self._achievement_pending.discard(session_id)
                self._achievement_tasks.pop(session_id, None)

        loop = asyncio.get_running_loop()
        self._achievement_tasks[session_id] = loop.create_task(_runner())
