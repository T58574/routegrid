"""Session state tracking — per-session metrics and persistence."""

import json
import logging
import uuid

from memory.db import get_connection, _db_lock

logger = logging.getLogger(__name__)

_CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS session_state (
    id TEXT PRIMARY KEY,
    started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_active TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    state_json TEXT DEFAULT '{}',
    summary TEXT DEFAULT ''
);
"""


async def _ensure_table() -> None:
    async with _db_lock:
        db = await get_connection()
        try:
            await db.execute(_CREATE_TABLE)
            await db.commit()
        finally:
            await db.close()


class StateTracker:
    """Persists lightweight session state across restarts.

    Named StateTracker to avoid collision with memory.sessions.SessionManager
    which handles chat history sessions.
    """

    def __init__(self) -> None:
        self._session_id: str = ""
        self._state: dict = {
            "tools_used": [],
            "topics": [],
            "files_touched": [],
            "message_count": 0,
            "plan_state": "",
        }

    async def start_session(self) -> str:
        """Create new session row, return session_id."""
        await _ensure_table()
        self._session_id = str(uuid.uuid4())
        async with _db_lock:
            db = await get_connection()
            try:
                await db.execute(
                    "INSERT INTO session_state (id, state_json) VALUES (?, ?)",
                    (self._session_id, json.dumps(self._state)),
                )
                await db.commit()
            finally:
                await db.close()
        logger.info(f"Session started: {self._session_id}")
        return self._session_id

    async def save_state(self, state: dict) -> None:
        """Merge state update and persist to DB."""
        self._state.update(state)
        if not self._session_id:
            return
        async with _db_lock:
            db = await get_connection()
            try:
                await db.execute(
                    "UPDATE session_state SET state_json = ?, last_active = CURRENT_TIMESTAMP WHERE id = ?",
                    (json.dumps(self._state), self._session_id),
                )
                await db.commit()
            finally:
                await db.close()

    async def end_session(self, summary: str) -> None:
        """Save final summary for this session."""
        if not self._session_id:
            return
        async with _db_lock:
            db = await get_connection()
            try:
                await db.execute(
                    "UPDATE session_state SET summary = ?, last_active = CURRENT_TIMESTAMP WHERE id = ?",
                    (summary, self._session_id),
                )
                await db.commit()
            finally:
                await db.close()
        logger.info(f"Session ended: {self._session_id}")

    async def get_last_session_summary(self) -> str:
        """Return the summary of the most recent completed session (not the current one)."""
        await _ensure_table()
        async with _db_lock:
            db = await get_connection()
            try:
                query = "SELECT summary FROM session_state WHERE id != ? AND summary != '' ORDER BY last_active DESC LIMIT 1"
                cursor = await db.execute(query, (self._session_id or "",))
                row = await cursor.fetchone()
                return row[0] if row else ""
            finally:
                await db.close()

    def record_tool(self, tool_name: str) -> None:
        """Track tool usage in current session state (in-memory, flushed on save_state)."""
        tools = self._state.setdefault("tools_used", [])
        if tool_name not in tools:
            tools.append(tool_name)

    def record_file(self, file_path: str) -> None:
        files = self._state.setdefault("files_touched", [])
        if file_path not in files:
            files.append(file_path)

    def increment_messages(self) -> int:
        self._state["message_count"] = self._state.get("message_count", 0) + 1
        return self._state["message_count"]

    @property
    def session_id(self) -> str:
        return self._session_id

    @property
    def state(self) -> dict:
        return self._state
