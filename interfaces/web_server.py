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
_PLAN_EVENT_RE = re.compile(r"\ue000(PLAN|PLAN_STEP|PLAN_COMPLETE):(.+?)\ue000", re.DOTALL)
_SUBAGENT_EVENT_RE = re.compile(r"\ue000(PARALLEL_PLAN|PARALLEL_PLAN_COMPLETE|SUBAGENT_EVENT):(.+?)\ue000", re.DOTALL)

WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "web")


def _make_auth_dependency(auth_token: str):
    async def _check_auth(request: Request):
        if not auth_token:
            return
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer ") or header[7:] != auth_token:
            raise HTTPException(status_code=401, detail="Unauthorized")
    return _check_auth


def create_web_app(orchestrator, memory, symbiont_engine, content_manager, stt=None, tts=None, app_db=None, auth_token: str = "", notifier=None, mcp_manager=None) -> FastAPI:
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
    app.state.mcp_manager = mcp_manager

    auth_dep = _make_auth_dependency(auth_token)

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline'; "
            "connect-src 'self' ws: wss:; "
            "img-src 'self' data: https:; "
            "media-src 'self' blob:"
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
                            # Sub-agent events (parallel execution)
                            subagent_events = _SUBAGENT_EVENT_RE.findall(chunk)
                            if subagent_events:
                                for event_type, event_data in subagent_events:
                                    await websocket.send_text(json.dumps({"type": event_type.lower(), "data": event_data}))
                                clean = _SUBAGENT_EVENT_RE.sub("", chunk).strip()
                                if not clean:
                                    continue
                                chunk = clean

                            # Plan events
                            plan_events = _PLAN_EVENT_RE.findall(chunk)
                            if plan_events:
                                for event_type, event_data in plan_events:
                                    await websocket.send_text(json.dumps({"type": event_type.lower(), "data": event_data}))
                                clean = _PLAN_EVENT_RE.sub("", chunk).strip()
                                if clean:
                                    tool_names = _TOOL_MARKER_RE.findall(clean)
                                    if tool_names:
                                        for name in tool_names:
                                            await websocket.send_text(json.dumps({"type": "tool", "name": name}))
                                    else:
                                        await websocket.send_text(json.dumps({"type": "chunk", "data": clean}))
                                continue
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

    @app.get("/api/stt/provider")
    async def get_stt_provider(_=Depends(auth_dep)):
        stt = app.state.stt
        if not stt:
            raise HTTPException(status_code=503, detail="STT not available")
        return {
            "provider": stt.provider,
            "available": stt.available_providers(),
        }

    @app.post("/api/stt/provider")
    async def set_stt_provider(request: Request, _=Depends(auth_dep)):
        stt = app.state.stt
        if not stt:
            raise HTTPException(status_code=503, detail="STT not available")
        body = await request.json()
        name = str(body.get("provider", "")).strip()
        if not name:
            raise HTTPException(status_code=400, detail="provider is required")
        try:
            stt.set_provider(name)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {"provider": stt.provider}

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
            exe_path = app_info.installed_path
            if not os.path.isfile(exe_path):
                raise HTTPException(status_code=404, detail=f"Executable not found: {exe_path}")
            await asyncio.to_thread(subprocess.Popen, [exe_path])
        elif app_info.launch_cmd:
            # launch_cmd is a trusted string from apps.json, use shell
            await asyncio.to_thread(subprocess.Popen, app_info.launch_cmd, shell=True)
        else:
            raise HTTPException(status_code=404, detail="App not installed")
        return {"ok": True, "name": app_info.name}

    # ── Tools ─────────────────────────────────────────────────────────────────

    @app.get("/api/tools")
    async def get_tools(_=Depends(auth_dep)):
        registry = app.state.orchestrator.tools
        return {
            "core": registry.get_core_tools_info(),
            "groups": registry.get_groups_info(),
        }

    @app.post("/api/tools/groups/{group}/toggle")
    async def post_toggle_tool_group(group: str, request: Request, _=Depends(auth_dep)):
        body = await request.json()
        enabled = bool(body.get("enabled", True))
        registry = app.state.orchestrator.tools
        if not registry.set_group_enabled(group, enabled):
            raise HTTPException(status_code=404, detail=f"Tool group '{group}' not found")
        return {"ok": True, "group": group, "enabled": enabled}

    # ── MCP Servers ────────────────────────────────────────────────────────

    @app.get("/api/mcp/servers")
    async def get_mcp_servers(_=Depends(auth_dep)):
        if not app.state.mcp_manager:
            return {"servers": []}
        return {"servers": app.state.mcp_manager.get_servers_info()}

    @app.post("/api/mcp/servers/{name}/toggle")
    async def post_mcp_toggle(name: str, request: Request, _=Depends(auth_dep)):
        if not re.match(r"^[a-z0-9_-]+$", name):
            raise HTTPException(status_code=400, detail="Invalid server name")
        if not app.state.mcp_manager:
            raise HTTPException(status_code=503, detail="MCP not available")
        body = await request.json()
        enabled = bool(body.get("enabled", True))
        registry = app.state.orchestrator.tools
        if not registry.set_group_enabled(f"mcp_{name}", enabled):
            raise HTTPException(status_code=404, detail=f"MCP server '{name}' not found")
        return {"ok": True, "name": name, "enabled": enabled}

    @app.post("/api/mcp/servers/{name}/reload")
    async def post_mcp_reload(name: str, _=Depends(auth_dep)):
        if not re.match(r"^[a-z0-9_-]+$", name):
            raise HTTPException(status_code=400, detail="Invalid server name")
        if not app.state.mcp_manager:
            raise HTTPException(status_code=503, detail="MCP not available")
        if name not in app.state.mcp_manager._servers:
            raise HTTPException(status_code=404, detail=f"MCP server '{name}' not found")
        ok = await app.state.mcp_manager.reload_server(name)
        if not ok:
            raise HTTPException(status_code=500, detail=f"Failed to reload '{name}'")
        return {"ok": True, "name": name}

    # ── Marketplace ────────────────────────────────────────────────────────────

    @app.get("/api/marketplace/search")
    async def marketplace_search(q: str = Query("", min_length=0), limit: int = Query(20, ge=1, le=50), _=Depends(auth_dep)):
        try:
            if not hasattr(app.state, "mcp_registry") or not app.state.mcp_registry:
                from mcp_client.registry import MCPRegistryClient
                app.state.mcp_registry = MCPRegistryClient()
            from mcp_client.installer import _sanitize_name
            installed = set()
            if app.state.mcp_manager:
                installed = set(app.state.mcp_manager._servers.keys())

            def _pkg_to_dict(r):
                return {
                    "name": r.name, "description": r.description,
                    "registry_type": r.registry_type, "package_id": r.package_id,
                    "version": r.version, "transport": r.transport,
                    "env_vars": r.env_vars, "repo_url": r.repo_url,
                    "source": r.source, "server_name": _sanitize_name(r.package_id),
                }

            if not q.strip():
                catalog = app.state.mcp_registry.get_featured()
                return {
                    "featured": {
                        cat: [_pkg_to_dict(r) for r in pkgs]
                        for cat, pkgs in catalog.items()
                    },
                    "installed": list(installed),
                }

            results = await app.state.mcp_registry.search(q.strip(), limit)
            return {
                "results": [_pkg_to_dict(r) for r in results],
                "installed": list(installed),
            }
        except Exception as e:
            logger.error(f"Marketplace search error: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail=str(e))

    @app.post("/api/marketplace/install")
    async def marketplace_install(request: Request, _=Depends(auth_dep)):
        try:
            from mcp_client.installer import generate_server_config, add_server_to_yaml, write_env_vars, _sanitize_name
            from mcp_client.registry import MCPPackageInfo
            body = await request.json()
            pkg_data = body.get("package_info", {})
            env_values = body.get("env_values", {})
            if not pkg_data.get("package_id"):
                raise HTTPException(status_code=400, detail="Missing package_id")
            pkg = MCPPackageInfo(
                name=pkg_data.get("name", ""),
                description=pkg_data.get("description", ""),
                registry_type=pkg_data.get("registry_type", "npm"),
                package_id=pkg_data.get("package_id", ""),
                version=pkg_data.get("version", ""),
                transport=pkg_data.get("transport", "stdio"),
                env_vars=pkg_data.get("env_vars", []),
                repo_url=pkg_data.get("repo_url", ""),
                source=pkg_data.get("source", ""),
            )
            name = _sanitize_name(pkg.package_id)
            config = generate_server_config(pkg)
            if env_values:
                write_env_vars(env_values)
                for k, v in env_values.items():
                    os.environ[k] = v
            add_server_to_yaml(name, config)
            connected = False
            tools = []
            error = ""
            if app.state.mcp_manager:
                connected, error = await app.state.mcp_manager.install_server(name, config)
                if connected:
                    server = app.state.mcp_manager._servers.get(name)
                    if server:
                        registry = app.state.orchestrator.tools
                        for tn in server.tools:
                            tool = registry._tools.get(tn)
                            if tool:
                                tools.append({"name": tn, "description": tool.description})
            return {"ok": True, "name": name, "connected": connected, "tools": tools, "error": error}
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Marketplace install error: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail=str(e))

    @app.post("/api/marketplace/uninstall/{name}")
    async def marketplace_uninstall(name: str, _=Depends(auth_dep)):
        from mcp_client.installer import remove_server_from_yaml
        if not re.match(r"^[a-z0-9_-]+$", name):
            raise HTTPException(status_code=400, detail="Invalid server name")
        if app.state.mcp_manager:
            await app.state.mcp_manager.uninstall_server(name)
        removed = remove_server_from_yaml(name)
        if not removed:
            raise HTTPException(status_code=404, detail=f"Server '{name}' not found in config")
        return {"ok": True, "name": name}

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

    # ── Volume / Media (UI-only, no LLM tools) ──────────────────────────────

    @app.get("/api/volume")
    async def get_volume_endpoint(_=Depends(auth_dep)):
        from tools.volume_control import get_volume
        result = await get_volume()
        # Parse "Volume: 50%, Muted: no"
        parts = result.split(", ")
        level = 50
        muted = False
        for p in parts:
            if p.startswith("Volume:"):
                try:
                    level = int(p.split(":")[1].strip().rstrip("%"))
                except ValueError:
                    pass
            elif p.startswith("Muted:"):
                muted = "yes" in p.lower()
        return {"level": level, "muted": muted}

    @app.post("/api/volume")
    async def set_volume_endpoint(request: Request, _=Depends(auth_dep)):
        from tools.volume_control import set_volume, set_mute
        body = await request.json()
        if "level" in body:
            try:
                level = int(body["level"])
            except (ValueError, TypeError):
                raise HTTPException(status_code=400, detail="level must be an integer")
            if not 0 <= level <= 100:
                raise HTTPException(status_code=400, detail="level must be 0-100")
            await set_volume(level)
        if "muted" in body:
            await set_mute(bool(body["muted"]))
        return {"ok": True}

    @app.post("/api/media")
    async def media_control_endpoint(request: Request, _=Depends(auth_dep)):
        try:
            import pyautogui
        except ImportError:
            raise HTTPException(status_code=503, detail="pyautogui not installed")
        body = await request.json()
        action = body.get("action", "")
        key_map = {
            "play": "playpause", "pause": "playpause",
            "next": "nexttrack", "previous": "prevtrack",
        }
        key = key_map.get(action)
        if not key:
            raise HTTPException(status_code=400, detail=f"Unknown action: {action}")
        await asyncio.to_thread(pyautogui.press, key)
        return {"ok": True, "action": action}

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

    # ── Architecture ──────────────────────────────────────────────────────────

    _arch_cache: dict = {"ts": 0.0, "data": None}

    def _count_loc_files(dir_path: str, extensions: tuple = (".py",)) -> tuple[int, int]:
        loc = 0
        files = 0
        if not os.path.isdir(dir_path):
            return 0, 0
        for root, _, filenames in os.walk(dir_path):
            for fname in filenames:
                if any(fname.endswith(ext) for ext in extensions):
                    files += 1
                    try:
                        with open(os.path.join(root, fname), encoding="utf-8", errors="ignore") as f:
                            loc += sum(1 for ln in f if ln.strip())
                    except OSError:
                        pass
        return loc, files

    @app.get("/api/architecture")
    async def get_architecture(_=Depends(auth_dep)):
        import time
        now = time.time()
        if _arch_cache["data"] and now - _arch_cache["ts"] < 60:
            return _arch_cache["data"]

        root = os.path.dirname(os.path.dirname(__file__))

        def loc(subdir: str, exts: tuple = (".py",)) -> tuple[int, int]:
            return _count_loc_files(os.path.join(root, subdir), exts)

        core_loc, core_files = loc("core")
        prov_loc, prov_files = loc("providers")
        tools_loc, tools_files = loc("tools")
        audio_loc, audio_files = loc("audio")
        mem_loc, mem_files = loc("memory")
        iface_loc, iface_files = loc("interfaces")
        sym_loc, sym_files = loc("symbiont")
        sched_loc, sched_files = loc("scheduler")
        mcp_loc, mcp_files = loc("mcp_client")
        web_loc, web_files = loc("web", (".js", ".css", ".html"))
        cli_loc, cli_files = loc("cli")
        data_loc, data_files = loc("data", (".yaml", ".json"))
        utils_loc, utils_files = loc("utils")

        # Count classes per module (approximate via grep-style scan)
        def count_classes(subdir: str) -> int:
            count = 0
            d = os.path.join(root, subdir)
            if not os.path.isdir(d):
                return 0
            for r, _, fnames in os.walk(d):
                for fn in fnames:
                    if fn.endswith(".py"):
                        try:
                            with open(os.path.join(r, fn), encoding="utf-8", errors="ignore") as f:
                                count += sum(1 for ln in f if ln.lstrip().startswith("class "))
                        except OSError:
                            pass
            return count

        nodes = [
            {
                "id": "core",
                "label": "Core",
                "group": "engine",
                "metrics": {"loc": core_loc, "files": core_files, "classes": count_classes("core")},
                "status": "healthy",
                "description": "ReAct orchestrator loop, multi-step planner, parallel sub-agents, context management, LLM router",
                "icon": "⚙️",
                "x_hint": 0.5, "y_hint": 0.3,
            },
            {
                "id": "providers",
                "label": "Providers",
                "group": "engine",
                "metrics": {"loc": prov_loc, "files": prov_files, "classes": count_classes("providers")},
                "status": "healthy",
                "description": "Multi-provider LLM abstraction: Anthropic, Gemini, OpenAI-compatible (Groq, Cerebras, OpenRouter). Config-driven routing and failover.",
                "icon": "🤖",
                "x_hint": 0.7, "y_hint": 0.2,
            },
            {
                "id": "tools",
                "label": "Tools",
                "group": "capabilities",
                "metrics": {"loc": tools_loc, "files": tools_files, "classes": count_classes("tools")},
                "status": "healthy",
                "description": "50+ LLM-callable async tools: PC control, file management, shell, notes, reminders, window management. Group-based filtering.",
                "icon": "🛠",
                "x_hint": 0.3, "y_hint": 0.5,
            },
            {
                "id": "audio",
                "label": "Audio",
                "group": "capabilities",
                "metrics": {"loc": audio_loc, "files": audio_files, "classes": count_classes("audio")},
                "status": "needs_work",
                "description": "STT via Groq Whisper / Speechmatics. TTS via edge-tts and ElevenLabs.",
                "icon": "🎙",
                "x_hint": 0.2, "y_hint": 0.3,
            },
            {
                "id": "memory",
                "label": "Memory",
                "group": "data",
                "metrics": {"loc": mem_loc, "files": mem_files, "classes": count_classes("memory")},
                "status": "healthy",
                "description": "SQLite + FTS5 semantic memory store. Pluggable backends (sqlite/supabase). Auto-summarization on context overflow.",
                "icon": "🧠",
                "x_hint": 0.5, "y_hint": 0.7,
            },
            {
                "id": "interfaces",
                "label": "Interfaces",
                "group": "interface",
                "metrics": {"loc": iface_loc, "files": iface_files, "classes": count_classes("interfaces")},
                "status": "healthy",
                "description": "FastAPI web server (REST + WebSocket streaming), Telegram alert bot, WebSocket notification broadcaster.",
                "icon": "🌐",
                "x_hint": 0.8, "y_hint": 0.5,
            },
            {
                "id": "symbiont",
                "label": "Symbiont",
                "group": "intelligence",
                "metrics": {"loc": sym_loc, "files": sym_files, "classes": count_classes("symbiont")},
                "status": "healthy",
                "description": "Background intelligence: 3 monitors (system/crypto/news), habit tracker, LLM morning briefing, 9 content feed sources.",
                "icon": "🔮",
                "x_hint": 0.2, "y_hint": 0.7,
            },
            {
                "id": "scheduler",
                "label": "Scheduler",
                "group": "intelligence",
                "metrics": {"loc": sched_loc, "files": sched_files, "classes": count_classes("scheduler")},
                "status": "healthy",
                "description": "APScheduler-driven jobs: feed polling, reminder delivery, mood check, morning briefing trigger.",
                "icon": "⏰",
                "x_hint": 0.1, "y_hint": 0.5,
            },
            {
                "id": "mcp_client",
                "label": "MCP Client",
                "group": "capabilities",
                "metrics": {"loc": mcp_loc, "files": mcp_files, "classes": count_classes("mcp_client")},
                "status": "healthy",
                "description": "Model Context Protocol client — connects to external MCP servers, auto-discovers and registers their tools as toggleable groups.",
                "icon": "🔌",
                "x_hint": 0.15, "y_hint": 0.15,
            },
            {
                "id": "web",
                "label": "Web UI",
                "group": "interface",
                "metrics": {"loc": web_loc, "files": web_files, "classes": 0},
                "status": "healthy",
                "description": "Vanilla JS SPA — dark glassmorphism theme. IIFE modules: NexusChat, NexusDashboard, NexusAPI, NexusApp. Markdown via marked.js + DOMPurify.",
                "icon": "🖥",
                "x_hint": 0.95, "y_hint": 0.3,
            },
            {
                "id": "cli",
                "label": "CLI",
                "group": "interface",
                "metrics": {"loc": cli_loc, "files": cli_files, "classes": count_classes("cli")},
                "status": "healthy",
                "description": "Rich-based TUI (Textual), startup display, setup commands for API keys and configuration.",
                "icon": "💻",
                "x_hint": 0.95, "y_hint": 0.7,
            },
            {
                "id": "data",
                "label": "Config & Data",
                "group": "data",
                "metrics": {"loc": data_loc, "files": data_files, "classes": 0},
                "status": "healthy",
                "description": "models.yaml (all LLM routing config), mcp_servers.yaml, apps.json, nexus.db (SQLite). Single source of truth for provider/model config.",
                "icon": "📊",
                "x_hint": 0.5, "y_hint": 0.9,
            },
            {
                "id": "utils",
                "label": "Utils",
                "group": "engine",
                "metrics": {"loc": utils_loc, "files": utils_files, "classes": count_classes("utils")},
                "status": "healthy",
                "description": "Shared utilities: output formatting, RU→EN translator (Google Translate) to reduce LLM tokenization cost on Cyrillic input.",
                "icon": "🧰",
                "x_hint": 0.65, "y_hint": 0.5,
            },
        ]

        # Edges derived from actual import analysis
        edges = [
            # core.orchestrator imports
            {"source": "core", "target": "providers", "label": "routes via"},
            {"source": "core", "target": "tools", "label": "executes"},
            {"source": "core", "target": "memory", "label": "stores/retrieves"},
            {"source": "core", "target": "utils", "label": "translates input"},
            # core.subagent imports
            {"source": "core", "target": "mcp_client", "label": "sub-agent tools"},
            # interfaces.web_server imports
            {"source": "interfaces", "target": "core", "label": "dispatches to"},
            {"source": "interfaces", "target": "memory", "label": "reads db"},
            {"source": "interfaces", "target": "providers", "label": "reloads config"},
            {"source": "interfaces", "target": "tools", "label": "notes/reminders"},
            # web frontend
            {"source": "web", "target": "interfaces", "label": "REST + WS"},
            # symbiont imports
            {"source": "symbiont", "target": "providers", "label": "LLM briefing"},
            {"source": "symbiont", "target": "memory", "label": "habits + feeds"},
            # tools imports
            {"source": "tools", "target": "symbiont", "label": "symbiont_tools"},
            {"source": "tools", "target": "memory", "label": "notes/reminders db"},
            {"source": "tools", "target": "scheduler", "label": "reminder jobs"},
            # mcp_client imports
            {"source": "mcp_client", "target": "tools", "label": "registers tools"},
            # providers imports
            {"source": "providers", "target": "data", "label": "reads models.yaml"},
            # symbiont config
            {"source": "symbiont", "target": "data", "label": "feed configs"},
            # mcp config
            {"source": "mcp_client", "target": "data", "label": "reads mcp_servers.yaml"},
            # scheduler triggers
            {"source": "scheduler", "target": "symbiont", "label": "triggers briefing"},
            {"source": "scheduler", "target": "interfaces", "label": "sends alerts"},
            # memory summarizer
            {"source": "memory", "target": "providers", "label": "LLM summarization"},
        ]

        improvements = [
            {
                "module": "core",
                "items": [
                    {"title": "Multi-user support", "description": "Replace asyncio.Lock single-user model with per-session contexts and isolated conversation histories", "priority": "medium", "effort": "high", "category": "feature"},
                    {"title": "Persistent sub-agent results", "description": "Cache parallel sub-agent results in memory so follow-up questions can reuse them without re-running", "priority": "low", "effort": "medium", "category": "optimization"},
                    {"title": "Self-correction budget per task", "description": "Reset correction budget per conversation turn instead of per session to allow more recovery in long sessions", "priority": "medium", "effort": "low", "category": "fix"},
                ],
            },
            {
                "module": "providers",
                "items": [
                    {"title": "Streaming tool calls", "description": "Support streaming responses even when tool use is active — currently switches to non-streaming on tool-bearing turns", "priority": "medium", "effort": "high", "category": "feature"},
                    {"title": "Cost tracking per provider", "description": "Track estimated token cost per provider and expose in /api/models — useful for quota-aware routing", "priority": "low", "effort": "medium", "category": "feature"},
                    {"title": "Provider health dashboard", "description": "Expose real-time latency and error rate metrics per provider for smarter routing decisions", "priority": "low", "effort": "medium", "category": "feature"},
                ],
            },
            {
                "module": "tools",
                "items": [
                    {"title": "Tool result caching", "description": "Cache read-only tool results (file reads, system info) for a short TTL to reduce redundant I/O in multi-step plans", "priority": "low", "effort": "low", "category": "optimization"},
                    {"title": "Tool usage analytics", "description": "Track which tools are used most/least per session and expose via API for UI display", "priority": "low", "effort": "low", "category": "feature"},
                    {"title": "Test coverage for tools", "description": "Add unit tests for core tools — notes, reminders, file management. Currently zero test coverage.", "priority": "high", "effort": "medium", "category": "quality"},
                ],
            },
            {
                "module": "audio",
                "items": [
                    {"title": "Wake word detection", "description": "Add always-on wake word (e.g. 'Hey NEXUS') using a local lightweight model like openWakeWord", "priority": "medium", "effort": "high", "category": "feature"},
                    {"title": "Streaming TTS playback", "description": "Stream TTS audio as it's generated rather than waiting for full synthesis — reduces perceived latency", "priority": "medium", "effort": "medium", "category": "optimization"},
                    {"title": "Voice activity detection", "description": "Add VAD to auto-stop recording on silence instead of requiring manual stop", "priority": "medium", "effort": "medium", "category": "feature"},
                ],
            },
            {
                "module": "memory",
                "items": [
                    {"title": "Vector embeddings", "description": "Add optional embedding-based semantic search alongside FTS5 for better fuzzy recall of related memories", "priority": "medium", "effort": "high", "category": "feature"},
                    {"title": "Memory decay / aging", "description": "Implement confidence decay over time for memories not reinforced — prevents stale facts from dominating context", "priority": "low", "effort": "medium", "category": "feature"},
                    {"title": "Memory categories UI", "description": "Expose memory categories in Web UI with filtering and bulk delete by category", "priority": "low", "effort": "low", "category": "ux"},
                ],
            },
            {
                "module": "interfaces",
                "items": [
                    {"title": "REST API versioning", "description": "Add /api/v1/ prefix with backward-compatible versioning before the API surface grows further", "priority": "low", "effort": "low", "category": "architecture"},
                    {"title": "WebSocket reconnection", "description": "Frontend should auto-reconnect on WS disconnect with exponential backoff", "priority": "medium", "effort": "low", "category": "fix"},
                    {"title": "API rate limiting", "description": "Add per-IP rate limiting on expensive endpoints (/api/voice, /api/chat/image) to prevent abuse", "priority": "medium", "effort": "low", "category": "security"},
                ],
            },
            {
                "module": "symbiont",
                "items": [
                    {"title": "Proactive suggestions", "description": "Push unsolicited suggestions to chat based on habit patterns — e.g. 'You usually review notes at this time'", "priority": "medium", "effort": "high", "category": "feature"},
                    {"title": "Custom monitor plugins", "description": "Allow defining custom monitors via YAML config without writing Python code", "priority": "low", "effort": "high", "category": "feature"},
                    {"title": "Feed summarization", "description": "LLM-summarize feed items daily into a digest rather than showing raw items", "priority": "low", "effort": "medium", "category": "feature"},
                ],
            },
            {
                "module": "scheduler",
                "items": [
                    {"title": "Job history / audit log", "description": "Persist scheduler job execution history with outcomes to SQLite for debugging missed jobs", "priority": "low", "effort": "low", "category": "observability"},
                    {"title": "Dynamic job scheduling via chat", "description": "Allow scheduling recurring jobs via natural language in chat (e.g. 'remind me every Monday at 9am')", "priority": "medium", "effort": "medium", "category": "feature"},
                ],
            },
            {
                "module": "mcp_client",
                "items": [
                    {"title": "MCP server health checks", "description": "Ping MCP servers periodically and auto-disable unreachable ones to avoid tool call failures", "priority": "medium", "effort": "low", "category": "reliability"},
                    {"title": "Tool result sandboxing", "description": "Run MCP tool results through stricter prompt injection filtering beyond current prefix tagging", "priority": "high", "effort": "medium", "category": "security"},
                    {"title": "MCP server discovery", "description": "Support automatic discovery of local MCP servers via a well-known registry or local socket", "priority": "low", "effort": "high", "category": "feature"},
                ],
            },
            {
                "module": "web",
                "items": [
                    {"title": "Mobile responsive layout", "description": "Web UI is desktop-only — add responsive breakpoints for tablet/phone use", "priority": "medium", "effort": "medium", "category": "ux"},
                    {"title": "Conversation export", "description": "Allow exporting chat history as Markdown or JSON from the UI", "priority": "low", "effort": "low", "category": "feature"},
                    {"title": "Keyboard shortcuts", "description": "Add keyboard shortcuts for common actions: new chat, toggle voice, submit message", "priority": "low", "effort": "low", "category": "ux"},
                ],
            },
            {
                "module": "cli",
                "items": [
                    {"title": "Interactive config wizard", "description": "Replace manual .env editing with an interactive TUI wizard for first-time setup", "priority": "medium", "effort": "medium", "category": "ux"},
                    {"title": "Health check command", "description": "Add 'python main.py check' that validates all API keys, DB integrity, and dependency availability", "priority": "medium", "effort": "low", "category": "devex"},
                ],
            },
            {
                "module": "data",
                "items": [
                    {"title": "Config hot-reload", "description": "Watch models.yaml and mcp_servers.yaml for changes and reload without restart using watchdog", "priority": "medium", "effort": "medium", "category": "devex"},
                    {"title": "DB migrations", "description": "Add Alembic or simple versioned migration scripts instead of relying on CREATE TABLE IF NOT EXISTS everywhere", "priority": "high", "effort": "medium", "category": "quality"},
                    {"title": "Config validation on startup", "description": "Validate models.yaml schema on startup and surface errors clearly instead of cryptic runtime failures", "priority": "medium", "effort": "low", "category": "quality"},
                ],
            },
            {
                "module": "utils",
                "items": [
                    {"title": "Translation caching", "description": "Cache RU→EN translations for identical inputs to avoid redundant Google Translate API calls in repeated queries", "priority": "low", "effort": "low", "category": "optimization"},
                    {"title": "Offline translation fallback", "description": "Fall back to a local model (e.g. argostranslate) when Google Translate is unavailable instead of passing raw Cyrillic to LLM", "priority": "medium", "effort": "medium", "category": "reliability"},
                ],
            },
        ]

        result = {"nodes": nodes, "edges": edges, "improvements": improvements}
        _arch_cache["ts"] = now
        _arch_cache["data"] = result
        return result

    # ── Static files (must be last) ───────────────────────────────────────────

    if os.path.isdir(WEB_DIR):
        app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="static")

    return app


async def start_web_server(app, host: str = "0.0.0.0", port: int = 8765):
    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    await server.serve()
