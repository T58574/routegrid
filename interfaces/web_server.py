import asyncio
import base64
import json
import logging
import re
import os
import subprocess
import psutil
from datetime import datetime, timedelta, timezone
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Depends, Query, UploadFile, File
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse, Response
from starlette.requests import Request
import uvicorn
from memory.db import get_connection
from core.orchestrator import TOOL_MARKER
from providers.loader import reload_config, create_providers, get_routing_table
from providers.base import TaskType
from tools.notes import create_note, toggle_note, delete_note
from tools.reminders import create_reminder, delete_reminder

logger = logging.getLogger(__name__)

_TOOL_MARKER_RE = re.compile(r"\ue000TOOL:(.+?)\ue000")

WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "web")


def _make_auth_dependency(auth_token: str):
    async def _check_auth(request: Request):
        if not auth_token:
            return
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer ") or header[7:] != auth_token:
            raise HTTPException(status_code=401, detail="Unauthorized")
    return _check_auth


def create_web_app(orchestrator, memory, symbiont_engine, content_manager, stt=None, tts=None, app_db=None, auth_token: str = "", notifier=None) -> FastAPI:
    app = FastAPI(title="NEXUS Web UI")
    app.state.orchestrator = orchestrator
    app.state.memory = memory
    app.state.symbiont_engine = symbiont_engine
    app.state.content_manager = content_manager
    app.state.stt = stt
    app.state.tts = tts
    app.state.app_db = app_db
    app.state.auth_token = auth_token
    app.state.user_mode = "auto"
    app.state.notifier = notifier

    auth_dep = _make_auth_dependency(auth_token)

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline'; "
            "connect-src 'self' ws: wss:; "
            "img-src 'self' data: https:"
        )
        return response

    # ── WebSocket /ws/chat ────────────────────────────────────────────────────

    @app.websocket("/ws/chat")
    async def ws_chat(websocket: WebSocket):
        token = websocket.query_params.get("token", "")
        if auth_token and token != auth_token:
            await websocket.close(code=4001)
            return

        await websocket.accept()
        if app.state.notifier:
            await app.state.notifier.register_ws(websocket)
        cancel_event = asyncio.Event()

        try:
            while True:
                raw = await websocket.receive_text()
                msg = json.loads(raw)

                if msg.get("type") == "cancel":
                    cancel_event.set()
                    continue

                if msg.get("type") == "message":
                    cancel_event.clear()
                    content = msg.get("content", "")
                    # Map user mode to force_light param
                    mode = app.state.user_mode
                    force_light = True if mode == "light" else (False if mode == "heavy" else None)
                    try:
                        async for chunk in orchestrator.process_message_stream(
                            content,
                            cancel_check=lambda: cancel_event.is_set(),
                            force_light=force_light,
                        ):
                            tool_names = _TOOL_MARKER_RE.findall(chunk)
                            if tool_names:
                                for name in tool_names:
                                    await websocket.send_text(json.dumps({"type": "tool", "name": name}))
                            else:
                                await websocket.send_text(json.dumps({"type": "chunk", "data": chunk}))
                        await websocket.send_text(json.dumps({"type": "done"}))
                    except Exception as e:
                        logger.error(f"ws_chat stream error: {e}", exc_info=True)
                        await websocket.send_text(json.dumps({"type": "error", "message": "Internal error"}))

        except WebSocketDisconnect:
            pass
        finally:
            if app.state.notifier:
                await app.state.notifier.unregister_ws(websocket)

    # ── REST GET endpoints ────────────────────────────────────────────────────

    @app.get("/api/status")
    async def get_status(_=Depends(auth_dep)):
        cpu = await asyncio.to_thread(psutil.cpu_percent, 0.5)
        ram = psutil.virtual_memory()
        disk = psutil.disk_usage("C:\\")

        router = orchestrator.router
        providers = []
        for name, provider in router.providers.items():
            providers.append({
                "name": name,
                "available": provider.is_available(),
                "on_cooldown": router._is_on_cooldown(name),
            })

        return {
            "cpu_percent": cpu,
            "ram_percent": ram.percent,
            "ram_used_gb": round(ram.used / 1e9, 2),
            "ram_total_gb": round(ram.total / 1e9, 2),
            "disk_percent": disk.percent,
            "disk_used_gb": round(disk.used / 1e9, 2),
            "disk_total_gb": round(disk.total / 1e9, 2),
            "providers": providers,
            "tools_count": len(orchestrator.tools._tools),
        }

    @app.get("/api/notes")
    async def get_notes(_=Depends(auth_dep)):
        db = await get_connection()
        try:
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

    @app.get("/api/feeds")
    async def get_feeds(_=Depends(auth_dep)):
        status = await content_manager.get_feed_status()
        return {"feeds": status}

    @app.get("/api/feeds/items")
    async def get_feed_items(limit: int = Query(20, le=100), _=Depends(auth_dep)):
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT * FROM content_items ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
            rows = await cursor.fetchall()
            cols = [d[0] for d in cursor.description]
            return {"items": [dict(zip(cols, row)) for row in rows]}
        finally:
            await db.close()

    @app.get("/api/monitors")
    async def get_monitors(_=Depends(auth_dep)):
        result = []
        db = await get_connection()
        try:
            for name, monitor in symbiont_engine.monitors.items():
                cursor = await db.execute(
                    "SELECT enabled FROM monitor_configs WHERE monitor_type = ?", (name,)
                )
                row = await cursor.fetchone()
                enabled = bool(row[0]) if row else True
                result.append({
                    "name": name,
                    "enabled": enabled,
                    "interval": getattr(monitor, "default_interval", None),
                    "config": getattr(monitor, "_config", {}),
                })
        finally:
            await db.close()
        return {"monitors": result}

    @app.get("/api/alerts")
    async def get_alerts(limit: int = Query(20, le=100), _=Depends(auth_dep)):
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT * FROM monitor_alerts ORDER BY created_at DESC LIMIT ?",
                (limit,),
            )
            rows = await cursor.fetchall()
            cols = [d[0] for d in cursor.description]
            return {"alerts": [dict(zip(cols, row)) for row in rows]}
        finally:
            await db.close()

    @app.get("/api/habits")
    async def get_habits(_=Depends(auth_dep)):
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT * FROM user_patterns WHERE confidence >= 0.5"
            )
            rows = await cursor.fetchall()
            cols = [d[0] for d in cursor.description]
            return {"habits": [dict(zip(cols, row)) for row in rows]}
        finally:
            await db.close()

    @app.get("/api/mood")
    async def get_mood(days: int = Query(30, le=365), _=Depends(auth_dep)):
        db = await get_connection()
        try:
            since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
            cursor = await db.execute(
                "SELECT * FROM mood_log WHERE created_at >= ? ORDER BY created_at DESC",
                (since,),
            )
            rows = await cursor.fetchall()
            cols = [d[0] for d in cursor.description]
            return {"entries": [dict(zip(cols, row)) for row in rows]}
        finally:
            await db.close()

    @app.get("/api/memories")
    async def get_memories(q: str = Query(""), _=Depends(auth_dep)):
        if q:
            results = await memory.search_memories(q)
            return results
        return []

    # ── REST POST endpoints ───────────────────────────────────────────────────

    @app.post("/api/clear")
    async def post_clear(_=Depends(auth_dep)):
        orchestrator.context.clear()
        return {"ok": True}

    @app.get("/api/mode")
    async def get_mode(_=Depends(auth_dep)):
        if not hasattr(app.state, '_mode_loaded') or not app.state._mode_loaded:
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
        if mode not in ("light", "heavy", "auto"):
            raise HTTPException(status_code=400, detail="mode must be light|heavy|auto")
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

    @app.post("/api/feeds/{name}/toggle")
    async def post_feed_toggle(name: str, request: Request, _=Depends(auth_dep)):
        body = await request.json()
        enabled = bool(body.get("enabled", True))
        result = await content_manager.toggle_feed(name, enabled)
        return {"ok": True, "result": result}

    @app.post("/api/feeds/{name}/check")
    async def post_feed_check(name: str, _=Depends(auth_dep)):
        if not content_manager.has_feed(name):
            raise HTTPException(status_code=404, detail=f"Feed '{name}' not found")
        await content_manager.check_feed(name)
        return {"ok": True}

    @app.post("/api/mood")
    async def post_mood(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        score = int(body.get("score", 3))
        if not 1 <= score <= 5:
            raise HTTPException(status_code=400, detail="score must be 1-5")
        note = str(body.get("note", ""))[:500]
        db = await get_connection()
        try:
            await db.execute(
                "INSERT INTO mood_log (score, note) VALUES (?, ?)",
                (score, note),
            )
            await db.commit()
        finally:
            await db.close()
        return {"ok": True}

    @app.post("/api/voice")
    async def post_voice(file: UploadFile = File(...), _=Depends(auth_dep)):
        if not app.state.stt:
            raise HTTPException(status_code=503, detail="STT not available")
        audio_bytes = await file.read()
        if len(audio_bytes) > 10 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="File too large")
        text = await app.state.stt.transcribe(audio_bytes, filename=file.filename or "voice.webm")
        if text.startswith("[STT Error"):
            raise HTTPException(status_code=500, detail=text)
        return {"text": text}

    # ── Memory ────────────────────────────────────────────────────────────────

    @app.post("/api/remember")
    async def post_remember(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        text = str(body.get("text", "")).strip()
        if not text:
            raise HTTPException(status_code=400, detail="text is required")
        await memory.save_memory(text, category="manual")
        return {"ok": True}

    @app.delete("/api/memories/{memory_id}")
    async def delete_memory_endpoint(memory_id: int, _=Depends(auth_dep)):
        db = await get_connection()
        try:
            cursor = await db.execute("SELECT id FROM memories WHERE id = ?", (memory_id,))
            row = await cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail=f"Memory {memory_id} not found")
            await db.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            await db.commit()
        finally:
            await db.close()
        return {"ok": True}

    # ── Notes CRUD ────────────────────────────────────────────────────────────

    @app.post("/api/notes")
    async def post_create_note(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        title = str(body.get("title", "")).strip()
        if not title:
            raise HTTPException(status_code=400, detail="title is required")
        list_name = str(body.get("list_name", "default"))
        result = await create_note(title=title, list_name=list_name)
        return {"ok": True, "result": result}

    @app.post("/api/notes/{note_id}/toggle")
    async def post_toggle_note(note_id: int, _=Depends(auth_dep)):
        result = await toggle_note(note_id)
        if "not found" in result:
            raise HTTPException(status_code=404, detail=result)
        return {"ok": True, "result": result}

    @app.delete("/api/notes/{note_id}")
    async def delete_note_endpoint(note_id: int, _=Depends(auth_dep)):
        result = await delete_note(note_id)
        if "not found" in result:
            raise HTTPException(status_code=404, detail=result)
        return {"ok": True, "result": result}

    # ── Reminders CRUD ────────────────────────────────────────────────────────

    @app.post("/api/reminders")
    async def post_create_reminder(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        text = str(body.get("text", "")).strip()
        remind_at = str(body.get("remind_at", "")).strip()
        if not text or not remind_at:
            raise HTTPException(status_code=400, detail="text and remind_at are required")
        cron = str(body.get("cron", ""))
        result = await create_reminder(text=text, remind_at=remind_at, repeat_cron=cron)
        if "Invalid" in result or "past" in result:
            raise HTTPException(status_code=400, detail=result)
        return {"ok": True, "result": result}

    @app.delete("/api/reminders/{reminder_id}")
    async def delete_reminder_endpoint(reminder_id: int, _=Depends(auth_dep)):
        result = await delete_reminder(reminder_id)
        if "not found" in result:
            raise HTTPException(status_code=404, detail=result)
        return {"ok": True, "result": result}

    # ── Models ────────────────────────────────────────────────────────────────

    @app.get("/api/models")
    async def get_models(_=Depends(auth_dep)):
        router = orchestrator.router
        providers_info = {}
        for name, provider in router.providers.items():
            chains = {}
            for tt, models in getattr(provider, "MODEL_CHAINS", {}).items():
                tt_key = tt.value if hasattr(tt, "value") else str(tt)
                chains[tt_key] = models
            providers_info[name] = {
                "available": provider.is_available(),
                "on_cooldown": router._is_on_cooldown(name),
                "quota": provider.get_quota_percent(),
                "supports_tools": getattr(provider, "supports_tools", False),
                "supports_streaming": getattr(provider, "supports_streaming", False),
                "chains": chains,
            }
        routing_info = {}
        for tt, pnames in router.ROUTING_TABLE.items():
            routing_info[tt.value if hasattr(tt, "value") else str(tt)] = pnames
        return {"providers": providers_info, "routing": routing_info}

    @app.post("/api/models/reload")
    async def post_models_reload(_=Depends(auth_dep)):
        router = orchestrator.router
        try:
            config = reload_config()
            new_routing, new_routing_light = get_routing_table(config)
            new_providers = create_providers(config)

            router.providers.clear()
            router.update_config(new_routing, new_routing_light)
            registered = []
            for prov in new_providers:
                try:
                    if prov.is_available():
                        router.register(prov)
                        registered.append(prov.name)
                except Exception as e:
                    logger.warning(f"Failed to register {prov.name}: {e}")

            summary_route = router.select_provider(TaskType.CHAT)
            if summary_route:
                sprov, smodel = summary_route
                orchestrator.context.summarizer.configure(sprov, smodel)

            logger.info(f"Models config reloaded via web API. Providers: {registered}")
            return {"ok": True, "providers": registered}
        except Exception as e:
            logger.error(f"Models reload failed: {e}")
            raise HTTPException(status_code=500, detail=str(e))

    # ── Apps ──────────────────────────────────────────────────────────────────

    @app.get("/api/apps")
    async def get_apps(_=Depends(auth_dep)):
        if not app.state.app_db:
            raise HTTPException(status_code=503, detail="App database not available")
        all_apps = app.state.app_db.get_all_apps()
        categories: dict[str, list] = {}
        for a in all_apps:
            cat = a.category
            if cat not in categories:
                categories[cat] = []
            categories[cat].append({
                "id": a.id,
                "name": a.name,
                "category": a.category,
                "installed": a.installed,
                "executable": a.executable,
            })
        return {"categories": categories}

    @app.post("/api/apps/{app_id}/launch")
    async def post_launch_app(app_id: str, _=Depends(auth_dep)):
        if not app.state.app_db:
            raise HTTPException(status_code=503, detail="App database not available")
        app_info = app.state.app_db.find_app(app_id)
        if not app_info:
            raise HTTPException(status_code=404, detail=f"App '{app_id}' not found")
        if app_info.installed and app_info.installed_path:
            cmd = f'"{app_info.installed_path}"'
        elif app_info.launch_cmd:
            cmd = app_info.launch_cmd
        else:
            raise HTTPException(status_code=404, detail="App not installed")
        await asyncio.to_thread(subprocess.Popen, cmd, shell=True)
        return {"ok": True, "name": app_info.name}

    # ── Monitors ──────────────────────────────────────────────────────────────

    @app.post("/api/monitors/{name}/toggle")
    async def post_monitor_toggle(name: str, request: Request, _=Depends(auth_dep)):
        body = await request.json()
        enabled = bool(body.get("enabled", True))
        db = await get_connection()
        try:
            await db.execute(
                "INSERT INTO monitor_configs (monitor_type, enabled) VALUES (?, ?) "
                "ON CONFLICT(monitor_type) DO UPDATE SET enabled = excluded.enabled",
                (name, int(enabled)),
            )
            await db.commit()
        finally:
            await db.close()
        return {"ok": True, "name": name, "enabled": enabled}

    @app.delete("/api/alerts/{alert_id}")
    async def delete_alert_endpoint(alert_id: int, _=Depends(auth_dep)):
        db = await get_connection()
        try:
            cursor = await db.execute("SELECT id FROM monitor_alerts WHERE id = ?", (alert_id,))
            row = await cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail=f"Alert {alert_id} not found")
            await db.execute("DELETE FROM monitor_alerts WHERE id = ?", (alert_id,))
            await db.commit()
        finally:
            await db.close()
        return {"ok": True}

    # ── TTS ───────────────────────────────────────────────────────────────────

    @app.post("/api/voice/tts")
    async def post_tts(request: Request, _=Depends(auth_dep)):
        if not app.state.tts:
            raise HTTPException(status_code=503, detail="TTS not available")
        body = await request.json()
        text = str(body.get("text", "")).strip()
        if not text:
            raise HTTPException(status_code=400, detail="text is required")
        audio_bytes = await app.state.tts.synthesize(text)
        return Response(content=audio_bytes, media_type="audio/mpeg")

    # ── Image analysis ────────────────────────────────────────────────────────

    @app.post("/api/chat/image")
    async def post_chat_image(file: UploadFile = File(...), caption: str = "", _=Depends(auth_dep)):
        image_bytes = await file.read()
        if len(image_bytes) > 20 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="File too large")
        b64 = base64.b64encode(image_bytes).decode()
        content = [
            {"type": "text", "text": caption or "What's in this image?"},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
        ]
        response = await orchestrator.process_message(content)
        return {"response": response}

    # ── Static files (must be last) ───────────────────────────────────────────

    if os.path.isdir(WEB_DIR):
        app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="static")

    return app


async def start_web_server(app, host: str = "0.0.0.0", port: int = 8765):
    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    await server.serve()
