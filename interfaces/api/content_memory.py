"""Content memory API — facts, core memory, feed items."""

from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, Query
from starlette.requests import Request

from memory.db import get_connection
from memory.timeline import get_timeline, get_timeline_stats


def register_content_memory_routes(app, auth_dep):
    @app.get("/api/notes")
    async def get_notes(request: Request, _=Depends(auth_dep)):
        archived = request.query_params.get("archived")
        db = await get_connection()
        try:
            if archived is not None:
                cursor = await db.execute(
                    "SELECT * FROM notes WHERE is_done = ? ORDER BY updated_at DESC",
                    (int(archived),),
                )
            else:
                cursor = await db.execute(
                    "SELECT * FROM notes ORDER BY is_done, created_at DESC"
                )
            rows = await cursor.fetchall()
            cols = [d[0] for d in cursor.description]
            return {"notes": [dict(zip(cols, row)) for row in rows]}
        finally:
            await db.close()

    @app.get("/api/reminders")
    async def get_reminders(_=Depends(auth_dep)):
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT * FROM reminders ORDER BY is_done, remind_at"
            )
            rows = await cursor.fetchall()
            cols = [d[0] for d in cursor.description]
            return {"reminders": [dict(zip(cols, row)) for row in rows]}
        finally:
            await db.close()

    @app.get("/api/memories")
    async def get_memories(q: str = Query(""), _=Depends(auth_dep)):
        if q:
            return await app.state.memory.search_memories(q)
        return []

    @app.get("/api/timeline")
    async def api_timeline(date: str = Query(""), _=Depends(auth_dep)):
        if not date:
            date = datetime.now().strftime("%Y-%m-%d")
        return await get_timeline(date)

    @app.get("/api/timeline/stats")
    async def api_timeline_stats(period: str = Query("day"), _=Depends(auth_dep)):
        if period not in ("day", "week", "month"):
            period = "day"
        return await get_timeline_stats(period)

    @app.post("/api/clear")
    async def post_clear(_=Depends(auth_dep)):
        app.state.orchestrator.context.clear()
        app.state.orchestrator.set_session_id("")
        return {"ok": True}

    @app.get("/api/sessions")
    async def get_sessions(q: str = "", _=Depends(auth_dep)):
        sm = app.state.session_manager
        if q:
            sessions = await sm.search_sessions(q)
        else:
            sessions = await sm.get_sessions()
        return {"sessions": sessions}

    @app.get("/api/sessions/achievements/summary")
    async def get_sessions_achievements_summary(_=Depends(auth_dep)):
        service = getattr(app.state, "session_achievements", None)
        if not service:
            raise HTTPException(
                status_code=503, detail="Session achievements unavailable"
            )
        return await service.get_summary()

    @app.get("/api/sessions/achievements/history")
    async def get_sessions_achievements_history(
        limit: int = Query(50, ge=1, le=500),
        session_id: str = "",
        _=Depends(auth_dep),
    ):
        service = getattr(app.state, "session_achievements", None)
        if not service:
            raise HTTPException(
                status_code=503, detail="Session achievements unavailable"
            )
        try:
            return await service.get_history(limit=limit, session_id=session_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.get("/api/sessions/{session_id}/achievements")
    async def get_session_achievements(session_id: str, _=Depends(auth_dep)):
        service = getattr(app.state, "session_achievements", None)
        if not service:
            raise HTTPException(
                status_code=503, detail="Session achievements unavailable"
            )
        try:
            return await service.recalculate_session(session_id)
        except ValueError as exc:
            text = str(exc)
            if "not found" in text:
                raise HTTPException(status_code=404, detail=text)
            raise HTTPException(status_code=400, detail=text)

    @app.post("/api/sessions/achievements/recompute")
    async def recompute_sessions_achievements(
        session_id: str = "",
        batch_size: int = Query(50, ge=1, le=500),
        limit: int = Query(0, ge=0, le=100000),
        _=Depends(auth_dep),
    ):
        service = getattr(app.state, "session_achievements", None)
        if not service:
            raise HTTPException(
                status_code=503, detail="Session achievements unavailable"
            )

        if session_id:
            try:
                return await service.recalculate_session(session_id)
            except ValueError as exc:
                text = str(exc)
                if "not found" in text:
                    raise HTTPException(status_code=404, detail=text)
                raise HTTPException(status_code=400, detail=text)

        try:
            return await service.recalculate_all_sessions(
                batch_size=batch_size,
                limit=limit,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.get("/api/sessions/{session_id}/messages")
    async def get_session_messages(session_id: str, _=Depends(auth_dep)):
        messages = await app.state.session_manager.get_messages(session_id)
        return {"messages": messages}

    @app.post("/api/sessions/new")
    async def create_session(_=Depends(auth_dep)):
        session_id = await app.state.session_manager.create_session()
        return {"session_id": session_id}

    @app.delete("/api/sessions/{session_id}")
    async def delete_session(session_id: str, _=Depends(auth_dep)):
        await app.state.session_manager.delete_session(session_id)
        return {"ok": True}

    @app.patch("/api/sessions/{session_id}")
    async def rename_session(session_id: str, request: Request, _=Depends(auth_dep)):
        body = await request.json()
        name = body.get("name", "")
        await app.state.session_manager.rename_session(session_id, name)
        return {"ok": True}

    @app.get("/api/mode")
    async def get_mode(_=Depends(auth_dep)):
        if not hasattr(app.state, "_mode_loaded") or not app.state._mode_loaded:
            db = await get_connection()
            try:
                cursor = await db.execute(
                    "SELECT config FROM monitor_configs WHERE monitor_type = '__user_mode'"
                )
                row = await cursor.fetchone()
                if row:
                    app.state.user_mode = row[0]
            finally:
                await db.close()
            app.state._mode_loaded = True
        return {"mode": app.state.user_mode or "auto"}

    @app.post("/api/mode")
    async def post_mode(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        mode = body.get("mode", "auto")
        if mode not in ("light", "heavy", "auto", "claude", "codex", "cursor"):
            raise HTTPException(
                status_code=400,
                detail="mode must be light|heavy|auto|claude|codex|cursor",
            )
        app.state.user_mode = mode
        db = await get_connection()
        try:
            await db.execute(
                "INSERT INTO monitor_configs (monitor_type, enabled, config) VALUES ('__user_mode', 1, ?) "
                "ON CONFLICT(monitor_type) DO UPDATE SET config = excluded.config",
                (mode,),
            )
            await db.commit()
        finally:
            await db.close()
        return {"ok": True, "mode": mode}

    # ── Smart Router settings ─────────────────────────────────────────────

    @app.get("/api/smart-router/settings")
    async def get_smart_router_settings(_=Depends(auth_dep)):
        sr = getattr(app.state, "smart_router", None)
        if sr is None:
            return {
                "confidence_threshold": 0.7,
                "llm_enabled": True,
                "cli_priority": "claude,codex,cursor",
            }
        return sr.get_settings()

    @app.post("/api/smart-router/settings")
    async def post_smart_router_settings(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        sr = getattr(app.state, "smart_router", None)
        if sr is None:
            raise HTTPException(status_code=500, detail="SmartRouter not initialized")
        sr.update_settings(
            confidence_threshold=body.get("confidence_threshold"),
            llm_enabled=body.get("llm_enabled"),
            cli_priority_str=body.get("cli_priority"),
        )
        return {"ok": True, **sr.get_settings()}
