"""Multi-orchestrator session persistence and replay."""

import json
import uuid

from memory.db import _db_lock, get_connection


class OrchestratorSessionStore:
    def __init__(self, db_factory=get_connection):
        self._db_factory = db_factory

    async def create_run(
        self,
        *,
        mode: str,
        goal: str,
        agents: list[dict],
        max_rounds: int = 3,
        session_id: str | None = None,
        run_id: str | None = None,
    ) -> str:
        rid = str(run_id or uuid.uuid4())
        agents_json = json.dumps(agents or [])
        async with _db_lock:
            db = await self._db_factory()
            try:
                await db.execute(
                    "INSERT INTO orchestrator_runs "
                    "(id, session_id, mode, goal, agents_json, max_rounds, status) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'running')",
                    (
                        rid,
                        session_id,
                        mode,
                        goal,
                        agents_json,
                        max_rounds,
                    ),
                )
                await db.commit()
            finally:
                await db.close()
        return rid

    async def append_event(self, run_id: str, event_type: str, payload: dict) -> None:
        async with _db_lock:
            db = await self._db_factory()
            try:
                await db.execute(
                    "INSERT INTO orchestrator_events (run_id, event_type, payload) VALUES (?, ?, ?)",
                    (run_id, event_type, json.dumps(payload or {})),
                )
                await db.execute(
                    "UPDATE orchestrator_runs SET updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (run_id,),
                )
                await db.commit()
            finally:
                await db.close()

    async def complete_run(
        self,
        run_id: str,
        *,
        final_output: str = "",
        steps_count: int = 0,
        status: str = "completed",
        error_message: str = "",
    ) -> None:
        async with _db_lock:
            db = await self._db_factory()
            try:
                await db.execute(
                    "UPDATE orchestrator_runs SET "
                    "status = ?, final_output = ?, steps_count = ?, error_message = ?, "
                    "updated_at = CURRENT_TIMESTAMP "
                    "WHERE id = ?",
                    (status, final_output, int(steps_count), error_message, run_id),
                )
                await db.commit()
            finally:
                await db.close()

    async def list_runs(self, *, session_id: str | None = None, limit: int = 30) -> list[dict]:
        query = (
            "SELECT id, session_id, mode, goal, agents_json, max_rounds, status, "
            "final_output, error_message, steps_count, created_at, updated_at "
            "FROM orchestrator_runs "
        )
        params: tuple = ()
        if session_id:
            query += "WHERE session_id = ? "
            params = (session_id,)
        query += "ORDER BY created_at DESC LIMIT ?"
        params = (*params, int(limit))

        async with _db_lock:
            db = await self._db_factory()
            try:
                cursor = await db.execute(query, params)
                rows = await cursor.fetchall()
            finally:
                await db.close()

        result = []
        for row in rows:
            result.append(self._row_to_run(row))
        return result

    async def get_run(self, run_id: str) -> dict | None:
        async with _db_lock:
            db = await self._db_factory()
            try:
                cursor = await db.execute(
                    "SELECT id, session_id, mode, goal, agents_json, max_rounds, status, "
                    "final_output, error_message, steps_count, created_at, updated_at "
                    "FROM orchestrator_runs WHERE id = ?",
                    (run_id,),
                )
                row = await cursor.fetchone()
            finally:
                await db.close()
        if not row:
            return None
        return self._row_to_run(row)

    async def get_events(self, run_id: str, limit: int = 1000) -> list[dict]:
        async with _db_lock:
            db = await self._db_factory()
            try:
                cursor = await db.execute(
                    "SELECT id, run_id, event_type, payload, created_at "
                    "FROM orchestrator_events WHERE run_id = ? ORDER BY id ASC LIMIT ?",
                    (run_id, int(limit)),
                )
                rows = await cursor.fetchall()
            finally:
                await db.close()

        events = []
        for row in rows:
            try:
                payload = json.loads(row[3] or "{}")
            except Exception:
                payload = {}
            events.append(
                {
                    "id": row[0],
                    "run_id": row[1],
                    "type": row[2],
                    "payload": payload,
                    "created_at": row[4],
                }
            )
        return events

    async def get_latest_run(self, session_id: str) -> dict | None:
        runs = await self.list_runs(session_id=session_id, limit=1)
        return runs[0] if runs else None

    @staticmethod
    def _row_to_run(row) -> dict:
        try:
            agents = json.loads(row[4] or "[]")
        except Exception:
            agents = []
        return {
            "id": row[0],
            "session_id": row[1],
            "mode": row[2],
            "goal": row[3],
            "agents": agents if isinstance(agents, list) else [],
            "max_rounds": row[5],
            "status": row[6],
            "final_output": row[7] or "",
            "error_message": row[8] or "",
            "steps_count": row[9] or 0,
            "created_at": row[10],
            "updated_at": row[11],
        }
