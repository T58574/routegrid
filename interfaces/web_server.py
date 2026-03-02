import asyncio
import base64
import json
import logging
import re
import os
import subprocess
import time
import uuid
import webbrowser
import psutil
import httpx
from datetime import datetime, timedelta, timezone
from fastapi import (
    FastAPI,
    WebSocket,
    WebSocketDisconnect,
    HTTPException,
    Depends,
    Query,
    UploadFile,
    File,
    Form,
)
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse, Response, StreamingResponse
from starlette.requests import Request
import uvicorn
from memory.db import get_connection, get_graph_data, get_node_links
from memory.graph_builder import build_session_links
from scheduler.metrics import scheduler_metrics
from core.orchestrator import TOOL_MARKER, ACTIVITY_MARKER
from providers.loader import (
    reload_config,
    create_providers,
    get_routing_table,
    validate_config,
    save_config,
    _DEFAULT_CONFIG_PATH,
)
from providers.base import TaskType, Message
from tools.notes import create_note, toggle_note, delete_note, update_note, archive_note
from tools.reminders import create_reminder, delete_reminder
from memory.timeline import get_timeline, get_timeline_stats
from memory import budget as budget_module
from core.claude_bridge import ClaudeBridge

logger = logging.getLogger(__name__)

_TOOL_MARKER_RE = re.compile(r"\ue000TOOL:(.+?)\ue000")
_PLAN_EVENT_RE = re.compile(
    r"\ue000(PLAN|PLAN_STEP|PLAN_COMPLETE|TOOL_DONE|TOOL_RESULT):(.*?)\ue000", re.DOTALL
)
_SUBAGENT_EVENT_RE = re.compile(
    r"\ue000(PARALLEL_PLAN|PARALLEL_PLAN_COMPLETE|SUBAGENT_EVENT):(.*?)\ue000",
    re.DOTALL,
)
_ACTIVITY_LOG_RE = re.compile(r"\ue000ACTIVITY_LOG:(.*?)\ue000", re.DOTALL)
_ERROR_RE = re.compile(r"\ue000ERROR:(.*?)\ue000", re.DOTALL)

WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "web")

_core_memory = None
_soul_engine = None
_fact_store = None


def set_soul_refs(core_memory, soul_engine, fact_store):
    global _core_memory, _soul_engine, _fact_store
    _core_memory = core_memory
    _soul_engine = soul_engine
    _fact_store = fact_store


def _make_auth_dependency(auth_token: str):
    async def _check_auth(request: Request):
        if not auth_token:
            return
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer ") or header[7:] != auth_token:
            raise HTTPException(status_code=401, detail="Unauthorized")

    return _check_auth


# ── Scheduler runtime metrics helpers ────────────────────────────


def _get_scheduler_runtime_metrics() -> dict:
    """Return scheduler runtime metrics dict to merge into module metrics."""
    try:
        summary = scheduler_metrics.get_summary()
        return {
            "jobs_executed": summary["executed"],
            "jobs_failed": summary["failed"],
            "jobs_missed": summary["missed"],
            "uptime_s": summary["uptime_s"],
        }
    except Exception:
        return {"jobs_executed": 0, "jobs_failed": 0, "jobs_missed": 0}


def _get_scheduler_status() -> str:
    """Derive scheduler health status from metrics."""
    try:
        summary = scheduler_metrics.get_summary()
        total = summary["executed"] + summary["failed"]
        if total == 0:
            return "healthy"  # no jobs ran yet
        error_rate = summary["failed"] / total if total else 0
        if summary["missed"] > 5 or error_rate > 0.1:
            return "degraded"
        if summary["missed"] > 0 or summary["failed"] > 0:
            return "warning"
        return "healthy"
    except Exception:
        return "healthy"


def create_web_app(
    orchestrator,
    memory,
    symbiont_engine,
    content_manager,
    stt=None,
    tts=None,
    app_db=None,
    auth_token: str = "",
    notifier=None,
    mcp_manager=None,
    session_manager=None,
    hook_manager=None,
    pipeline_engine=None,
    gamification_engine=None,
) -> FastAPI:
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
    app.state.session_manager = session_manager
    app.state.hook_manager = hook_manager
    app.state.pipeline_engine = pipeline_engine
    app.state.gamification_engine = gamification_engine
    app.state.last_health_check: dict | None = None
    app.state.claude_bridge: ClaudeBridge | None = None

    auth_dep = _make_auth_dependency(auth_token)

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "connect-src 'self' ws: wss:; "
            "img-src 'self' data: https:; "
            "media-src 'self' blob:"
        )
        return response

    # ── WebSocket /ws/chat ────────────────────────────────────────────────────

    async def _generate_session_name(ws, sm, session_id, text, router):
        try:
            name = await sm.generate_session_name(text, router)
            if name:
                await sm.rename_session(session_id, name)
                asyncio.ensure_future(build_session_links(session_id, sm, router))
                try:
                    await ws.send_text(
                        json.dumps(
                            {
                                "type": "session_named",
                                "session_id": session_id,
                                "name": name,
                            }
                        )
                    )
                except Exception:
                    pass  # WS may have closed
        except Exception as e:
            logger.warning(f"Session name generation failed: {e}")

    @app.websocket("/ws/chat")
    async def ws_chat(websocket: WebSocket):
        token = websocket.query_params.get("token", "")
        if auth_token and token != auth_token:
            await websocket.close(code=4001)
            return

        await websocket.accept()
        if app.state.notifier:
            await app.state.notifier.register_ws(websocket)

        # Push last health check result if any provider had failures
        last_hc = app.state.last_health_check
        if last_hc and any(not v.get("ok") for v in last_hc.values()):
            try:
                await websocket.send_text(
                    json.dumps({"type": "health_alert", "providers": last_hc})
                )
            except Exception:
                pass

        cancel_event = asyncio.Event()

        try:
            while True:
                raw = await websocket.receive_text()
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    await websocket.send_text(
                        json.dumps({"type": "error", "message": "Invalid JSON"})
                    )
                    continue

                if msg.get("type") == "cancel":
                    cancel_event.set()
                    continue

                if msg.get("type") == "message":
                    cancel_event.clear()
                    content = msg.get("content", "")
                    session_id = msg.get("session_id") or ""
                    sm = app.state.session_manager

                    if sm:
                        if not session_id:
                            session_id = await sm.create_session()
                        # Switch orchestrator context if session changed
                        if session_id != orchestrator._session_id:
                            history = await sm.get_messages(session_id, limit=50)
                            await orchestrator.load_session(session_id, history)
                        await sm.add_message(session_id, "user", content)

                    # Ensure mode is loaded from DB on first use
                    if not getattr(app.state, "_mode_loaded", False):
                        try:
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
                        except Exception:
                            pass
                        app.state._mode_loaded = True

                    mode = app.state.user_mode
                    full_response_parts = []
                    try:
                        # ── Claude mode ──────────────────────────────────
                        if mode == "claude":
                            bridge = app.state.claude_bridge
                            if bridge is None:
                                cs = await _load_claude_settings()
                                bridge = ClaudeBridge(
                                    system_prompt=cs["system_prompt"],
                                    model=cs["model"],
                                    allowed_tools=cs["allowed_tools"],
                                )
                                app.state.claude_bridge = bridge

                            async for event in bridge.stream_response(content):
                                etype = event.get("type")
                                if etype == "chunk":
                                    full_response_parts.append(event["data"])
                                    await websocket.send_text(json.dumps(event))
                                elif etype == "tool":
                                    await websocket.send_text(
                                        json.dumps(
                                            {
                                                "type": "claude_tool",
                                                "name": event["name"],
                                            }
                                        )
                                    )
                                elif etype == "done":
                                    # Save to session manager
                                    if sm and session_id:
                                        full_response = "".join(full_response_parts)
                                        await sm.add_message(
                                            session_id, "assistant", full_response
                                        )
                                        session_info = await sm.get_session(session_id)
                                        is_first = (
                                            session_info
                                            and session_info["message_count"] <= 2
                                        )
                                        if is_first:
                                            asyncio.ensure_future(
                                                _generate_session_name(
                                                    websocket,
                                                    sm,
                                                    session_id,
                                                    content,
                                                    orchestrator.router,
                                                )
                                            )
                                    event["session_id"] = session_id
                                    event["working_project"] = None
                                    await websocket.send_text(json.dumps(event))
                                elif etype == "error":
                                    await websocket.send_text(json.dumps(event))

                        # ── NEXUS mode (auto/light/heavy) ────────────────
                        else:
                            force_light = (
                                True
                                if mode == "light"
                                else (False if mode == "heavy" else None)
                            )
                            async for chunk in orchestrator.process_message_stream(
                                content,
                                cancel_check=lambda: cancel_event.is_set(),
                                force_light=force_light,
                            ):
                                # Error events — send as typed error, not raw text
                                error_events = _ERROR_RE.findall(chunk)
                                if error_events:
                                    for error_msg in error_events:
                                        await websocket.send_text(
                                            json.dumps(
                                                {"type": "error", "message": error_msg}
                                            )
                                        )
                                    continue

                                # Activity log events
                                activity_events = _ACTIVITY_LOG_RE.findall(chunk)
                                if activity_events:
                                    for raw in activity_events:
                                        try:
                                            parsed = json.loads(raw)
                                        except Exception:
                                            parsed = {"raw": raw}
                                        await websocket.send_text(
                                            json.dumps(
                                                {"type": "activity_log", "data": parsed}
                                            )
                                        )
                                    chunk = _ACTIVITY_LOG_RE.sub("", chunk)
                                    if not chunk.strip():
                                        continue

                                # Sub-agent events (parallel execution)
                                subagent_events = _SUBAGENT_EVENT_RE.findall(chunk)
                                if subagent_events:
                                    for event_type, event_data in subagent_events:
                                        await websocket.send_text(
                                            json.dumps(
                                                {
                                                    "type": event_type.lower(),
                                                    "data": event_data,
                                                }
                                            )
                                        )
                                    clean = _SUBAGENT_EVENT_RE.sub("", chunk).strip()
                                    if not clean:
                                        continue
                                    chunk = clean

                                # Plan events
                                plan_events = _PLAN_EVENT_RE.findall(chunk)
                                if plan_events:
                                    for event_type, event_data in plan_events:
                                        await websocket.send_text(
                                            json.dumps(
                                                {
                                                    "type": event_type.lower(),
                                                    "data": event_data,
                                                }
                                            )
                                        )
                                    clean = _PLAN_EVENT_RE.sub("", chunk).strip()
                                    if clean:
                                        tool_names = _TOOL_MARKER_RE.findall(clean)
                                        if tool_names:
                                            for name in tool_names:
                                                await websocket.send_text(
                                                    json.dumps(
                                                        {"type": "tool", "name": name}
                                                    )
                                                )
                                        else:
                                            full_response_parts.append(clean)
                                            await websocket.send_text(
                                                json.dumps(
                                                    {"type": "chunk", "data": clean}
                                                )
                                            )
                                    continue
                                tool_names = _TOOL_MARKER_RE.findall(chunk)
                                if tool_names:
                                    for name in tool_names:
                                        await websocket.send_text(
                                            json.dumps({"type": "tool", "name": name})
                                        )
                                else:
                                    full_response_parts.append(chunk)
                                    await websocket.send_text(
                                        json.dumps({"type": "chunk", "data": chunk})
                                    )

                            if sm and session_id:
                                full_response = "".join(full_response_parts)
                                await sm.add_message(
                                    session_id, "assistant", full_response
                                )
                                session_info = await sm.get_session(session_id)
                                is_first = (
                                    session_info and session_info["message_count"] <= 2
                                )
                                if is_first:
                                    asyncio.ensure_future(
                                        _generate_session_name(
                                            websocket,
                                            sm,
                                            session_id,
                                            content,
                                            orchestrator.router,
                                        )
                                    )

                            stats = orchestrator.get_session_stats()
                            ctx_win = getattr(orchestrator, "_last_context_window", 0)
                            last_in = getattr(orchestrator, "_last_input_tokens", 0)
                            ctx_pct = (
                                min(round(last_in / ctx_win * 100), 100)
                                if ctx_win
                                else 0
                            )
                            done_payload = {
                                "type": "done",
                                "session_id": session_id,
                                "model": stats.get("last_model", ""),
                                "provider": stats.get("last_provider", ""),
                                "total_tokens": stats.get("total_tokens", 0),
                                "input_tokens": stats.get("input_tokens", 0),
                                "output_tokens": stats.get("output_tokens", 0),
                                "context_pct": ctx_pct,
                            }
                            wp_root = getattr(
                                orchestrator.context, "_working_project_root", ""
                            )
                            wp_md = getattr(
                                orchestrator.context, "_working_project_md", ""
                            )
                            if wp_root and wp_md:
                                done_payload["working_project"] = {
                                    "path": os.path.normpath(wp_root),
                                    "name": os.path.basename(os.path.normpath(wp_root)),
                                    "has_docs": True,
                                }
                            else:
                                done_payload["working_project"] = None
                            await websocket.send_text(json.dumps(done_payload))

                    except Exception as e:
                        logger.error(f"ws_chat stream error: {e}", exc_info=True)
                        await websocket.send_text(
                            json.dumps({"type": "error", "message": "Internal error"})
                        )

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
            providers.append(
                {
                    "name": name,
                    "available": provider.is_available(),
                    "on_cooldown": router._is_on_cooldown(name),
                }
            )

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

    @app.get("/api/health-check")
    async def api_health_check(_=Depends(auth_dep)):
        router = orchestrator.router
        results = {}
        for name, provider in router.providers.items():
            try:
                result = await asyncio.wait_for(provider.health_check(), timeout=15)
                models = []
                for chain in getattr(provider, "MODEL_CHAINS", {}).values():
                    for m in chain:
                        if m not in models:
                            models.append(m)
                for chain in getattr(provider, "MODEL_CHAINS_LIGHT", {}).values():
                    for m in chain:
                        if m not in models:
                            models.append(m)
                result["models"] = models
                results[name] = result
            except asyncio.TimeoutError:
                results[name] = {
                    "ok": False,
                    "latency_ms": 15000,
                    "error": "Timeout (15s)",
                    "models": [],
                }
            except Exception as e:
                results[name] = {
                    "ok": False,
                    "latency_ms": 0,
                    "error": str(e)[:200],
                    "models": [],
                }
        app.state.last_health_check = results
        return {"providers": results}

    @app.get("/api/scheduler/metrics")
    async def api_scheduler_metrics(_=Depends(auth_dep)):
        """Return detailed scheduler metrics: summary + per-job breakdown + recent errors."""
        return {
            "summary": scheduler_metrics.get_summary(),
            "status_line": scheduler_metrics.format_status_line(),
            "per_job": scheduler_metrics.get_per_job(),
            "recent_errors": scheduler_metrics.get_recent_errors(limit=20),
            "status": _get_scheduler_status(),
        }

    @app.post("/api/models/test")
    async def api_models_test(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        provider_name = body.get("provider")
        model = body.get("model")
        if not provider_name or not model:
            raise HTTPException(
                status_code=400, detail="provider and model are required"
            )

        router = orchestrator.router
        provider = router.providers.get(provider_name)
        if not provider:
            raise HTTPException(
                status_code=400, detail=f"Provider '{provider_name}' not found"
            )

        t0 = time.time()
        try:
            result = await asyncio.wait_for(
                provider.complete(
                    [Message(role="user", content="Say hi")],
                    model,
                    tools=None,
                    stream=False,
                ),
                timeout=20,
            )
            latency_ms = int((time.time() - t0) * 1000)
            return {
                "ok": True,
                "provider": provider_name,
                "model": model,
                "latency_ms": latency_ms,
                "error": None,
                "tokens": {
                    "input": result.input_tokens,
                    "output": result.output_tokens,
                },
            }
        except asyncio.TimeoutError:
            return {
                "ok": False,
                "provider": provider_name,
                "model": model,
                "latency_ms": 20000,
                "error": "Timeout (20s)",
                "tokens": {"input": 0, "output": 0},
            }
        except Exception as e:
            latency_ms = int((time.time() - t0) * 1000)
            return {
                "ok": False,
                "provider": provider_name,
                "model": model,
                "latency_ms": latency_ms,
                "error": str(e)[:500],
                "tokens": {"input": 0, "output": 0},
            }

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
                    "SELECT enabled FROM monitor_configs WHERE monitor_type = ?",
                    (name,),
                )
                row = await cursor.fetchone()
                enabled = bool(row[0]) if row else True
                result.append(
                    {
                        "name": name,
                        "enabled": enabled,
                        "interval": getattr(monitor, "default_interval", None),
                        "config": getattr(monitor, "_config", {}),
                    }
                )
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

    # ── Habit Rules CRUD ────────────────────────────────────────────────────

    @app.get("/api/habits/rules")
    async def get_habit_rules(_=Depends(auth_dep)):
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT * FROM custom_habit_rules ORDER BY created_at DESC"
            )
            rows = await cursor.fetchall()
            cols = [d[0] for d in cursor.description]
            rules = []
            for row in rows:
                r = dict(zip(cols, row))
                r["active"] = bool(r.get("active", 1))
                rules.append(r)
            return {"rules": rules}
        finally:
            await db.close()

    @app.post("/api/habits/rules")
    async def post_habit_rule(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        name = str(body.get("name", "")).strip()
        pattern = str(body.get("pattern", "")).strip()
        topic = str(body.get("topic", "")).strip()
        if not name or not pattern or not topic:
            raise HTTPException(
                status_code=400, detail="name, pattern, and topic are required"
            )
        db = await get_connection()
        try:
            cursor = await db.execute(
                "INSERT INTO custom_habit_rules (name, pattern, topic, active) VALUES (?, ?, ?, 1)",
                (name, pattern, topic),
            )
            await db.commit()
            rule_id = cursor.lastrowid
        finally:
            await db.close()
        if symbiont_engine and symbiont_engine.habit_tracker:
            await symbiont_engine.habit_tracker.reload_custom_rules()
        return {"ok": True, "id": rule_id}

    @app.patch("/api/habits/rules/{rule_id}")
    async def patch_habit_rule(rule_id: int, request: Request, _=Depends(auth_dep)):
        body = await request.json()
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT id FROM custom_habit_rules WHERE id = ?", (rule_id,)
            )
            if not await cursor.fetchone():
                raise HTTPException(status_code=404, detail="Rule not found")
            fields, values = [], []
            for field in ("name", "pattern", "topic"):
                if field in body:
                    fields.append(f"{field} = ?")
                    values.append(str(body[field]).strip())
            if "active" in body:
                fields.append("active = ?")
                values.append(1 if body["active"] else 0)
            if fields:
                values.append(rule_id)
                await db.execute(
                    f"UPDATE custom_habit_rules SET {', '.join(fields)} WHERE id = ?",
                    values,
                )
                await db.commit()
        finally:
            await db.close()
        if symbiont_engine and symbiont_engine.habit_tracker:
            await symbiont_engine.habit_tracker.reload_custom_rules()
        return {"ok": True}

    @app.delete("/api/habits/rules/{rule_id}")
    async def delete_habit_rule(rule_id: int, _=Depends(auth_dep)):
        db = await get_connection()
        try:
            cursor = await db.execute(
                "DELETE FROM custom_habit_rules WHERE id = ?", (rule_id,)
            )
            await db.commit()
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="Rule not found")
        finally:
            await db.close()
        if symbiont_engine and symbiont_engine.habit_tracker:
            await symbiont_engine.habit_tracker.reload_custom_rules()
        return {"ok": True}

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

    # ── Timeline endpoints ─────────────────────────────────────────────────────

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

    # ── REST POST endpoints ───────────────────────────────────────────────────

    @app.post("/api/clear")
    async def post_clear(_=Depends(auth_dep)):
        orchestrator.context.clear()
        orchestrator.set_session_id("")
        return {"ok": True}

    # ── Sessions endpoints ────────────────────────────────────────────────────

    @app.get("/api/sessions")
    async def get_sessions(q: str = "", _=Depends(auth_dep)):
        if q:
            sessions = await app.state.session_manager.search_sessions(q)
        else:
            sessions = await app.state.session_manager.get_sessions()
        return {"sessions": sessions}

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
        if mode not in ("light", "heavy", "auto", "claude"):
            raise HTTPException(
                status_code=400, detail="mode must be light|heavy|auto|claude"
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

    # ── Claude settings ──────────────────────────────────────────────────────

    _CLAUDE_DEFAULT_TOOLS = [
        "Read",
        "Write",
        "Edit",
        "Bash",
        "WebSearch",
        "WebFetch",
        "Glob",
        "Grep",
    ]

    async def _load_claude_settings():
        from config import settings as cfg

        defaults = {
            "model": cfg.claude_model or "",
            "system_prompt": cfg.claude_system_prompt or "",
            "allowed_tools": list(_CLAUDE_DEFAULT_TOOLS),
        }
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT config FROM monitor_configs WHERE monitor_type = '__claude_settings'"
            )
            row = await cursor.fetchone()
        finally:
            await db.close()
        if row:
            saved = json.loads(row[0])
            defaults.update({k: v for k, v in saved.items() if v is not None})
        return defaults

    @app.get("/api/claude/settings")
    async def get_claude_settings(_=Depends(auth_dep)):
        data = await _load_claude_settings()
        bridge = app.state.claude_bridge
        data["connected"] = bridge.is_connected if bridge else False
        return data

    @app.put("/api/claude/settings")
    async def put_claude_settings(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        current = await _load_claude_settings()

        if "model" in body:
            current["model"] = body["model"]
        if "system_prompt" in body:
            current["system_prompt"] = body["system_prompt"]
        if "allowed_tools" in body:
            tools = body["allowed_tools"]
            if isinstance(tools, list):
                current["allowed_tools"] = [
                    t for t in tools if t in _CLAUDE_DEFAULT_TOOLS
                ]

        db = await get_connection()
        try:
            await db.execute(
                "INSERT INTO monitor_configs (monitor_type, enabled, config) "
                "VALUES ('__claude_settings', 1, ?) "
                "ON CONFLICT(monitor_type) DO UPDATE SET config = excluded.config",
                (json.dumps(current),),
            )
            await db.commit()
        finally:
            await db.close()

        # Reconnect bridge with new settings
        bridge = app.state.claude_bridge
        if bridge is not None:
            await bridge.disconnect()
            app.state.claude_bridge = None

        return {"ok": True, **current}

    @app.post("/api/claude/test")
    async def test_claude(_=Depends(auth_dep)):
        cs = await _load_claude_settings()
        bridge = ClaudeBridge(
            system_prompt=cs["system_prompt"],
            model=cs["model"] or "",
            allowed_tools=cs["allowed_tools"],
        )
        try:
            t0 = time.monotonic()
            await bridge.ensure_connected()
            latency = round((time.monotonic() - t0) * 1000)
            await bridge.disconnect()
            return {"ok": True, "latency_ms": latency}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @app.post("/api/claude/reconnect")
    async def reconnect_claude(_=Depends(auth_dep)):
        bridge = app.state.claude_bridge
        if bridge:
            await bridge.disconnect()
        app.state.claude_bridge = None
        return {"ok": True}

    # ── Weather widget ────────────────────────────────────────────────────────
    _wttr_cache: dict = {}

    @app.get("/api/weather")
    async def get_weather_widget(
        city: str | None = Query(default=None),
        request: Request = None,
        _=Depends(auth_dep),
    ):
        target_city = city
        if not target_city:
            try:
                client_ip = request.client.host if request else "127.0.0.1"
                if client_ip in ("127.0.0.1", "::1"):
                    target_city = getattr(orchestrator.config, "default_city", "Moscow")
                else:
                    async with httpx.AsyncClient(timeout=5) as hc:
                        geo = await hc.get(
                            f"http://ip-api.com/json/{client_ip}?fields=city"
                        )
                        target_city = geo.json().get("city") or "Moscow"
            except Exception:
                target_city = "Moscow"

        cache_key = target_city.lower().strip()
        cached = _wttr_cache.get(cache_key)
        if cached and (datetime.now() - cached["ts"]).total_seconds() < 1800:
            return cached["data"]

        try:
            async with httpx.AsyncClient(
                timeout=10, headers={"User-Agent": "NEXUS/2.0"}
            ) as hc:
                resp = await hc.get(f"https://wttr.in/{target_city}?format=j1")
                resp.raise_for_status()
                raw = resp.json()
            cur = raw["current_condition"][0]
            area = raw.get("nearest_area", [{}])[0]
            area_name = area.get("areaName", [{}])[0].get("value", target_city)
            country = area.get("country", [{}])[0].get("value", "")
            result = {
                "city": f"{area_name}, {country}" if country else area_name,
                "temp_c": int(cur["temp_C"]),
                "feels_like_c": int(cur["FeelsLikeC"]),
                "description": cur["weatherDesc"][0]["value"],
                "weather_code": cur["weatherCode"],
                "humidity": int(cur["humidity"]),
                "wind_kmph": int(cur["windspeedKmph"]),
                "wind_dir": cur.get("winddir16Point", ""),
            }
            _wttr_cache[cache_key] = {"ts": datetime.now(), "data": result}
            return result
        except Exception as e:
            logger.warning(f"Weather widget fetch failed: {e}")
            raise HTTPException(status_code=503, detail="Weather service unavailable")

    # ── Daily briefing ───────────────────────────────────────────────────────

    @app.get("/api/briefing")
    async def get_briefing(_=Depends(auth_dep)):
        today = datetime.now().strftime("%Y-%m-%d")
        # Check if already shown today
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT value FROM app_state WHERE key = 'briefing_last_shown'"
            )
            row = await cursor.fetchone()
            if row and row[0] == today:
                return {"show": False}
        finally:
            await db.close()

        # Gather data for briefing
        data_parts = []

        # Current time & day
        now = datetime.now()
        weekdays_ru = [
            "понедельник",
            "вторник",
            "среда",
            "четверг",
            "пятница",
            "суббота",
            "воскресенье",
        ]
        data_parts.append(
            f"Current time: {now.strftime('%H:%M')}, {weekdays_ru[now.weekday()]}, {now.strftime('%d.%m.%Y')}"
        )

        # Recent sessions (last 5)
        if session_manager:
            try:
                sessions = await session_manager.get_sessions(limit=5)
                if sessions:
                    sess_info = "; ".join(
                        f"{s.get('name') or s.get('first_message', 'unnamed')[:40]} ({s.get('message_count', 0)} msgs)"
                        for s in sessions
                    )
                    data_parts.append(f"Recent sessions: {sess_info}")
            except Exception:
                pass

        # Today's reminders
        try:
            db2 = await get_connection()
            try:
                cursor = await db2.execute(
                    "SELECT text, remind_at FROM reminders WHERE is_done = 0 AND date(remind_at) <= date('now', 'localtime') ORDER BY remind_at"
                )
                rows = await cursor.fetchall()
                if rows:
                    rem_info = "; ".join(f"{r[0]} ({r[1]})" for r in rows[:10])
                    data_parts.append(f"Active reminders: {rem_info}")
            finally:
                await db2.close()
        except Exception:
            pass

        # Weather
        try:
            city = getattr(orchestrator.config, "default_city", "Moscow")
            cache_key = city.lower().strip()
            cached = _wttr_cache.get(cache_key)
            if cached and (datetime.now() - cached["ts"]).total_seconds() < 1800:
                w = cached["data"]
                data_parts.append(
                    f"Weather: {w['temp_c']}°C, feels like {w['feels_like_c']}°C, {w['description']}, {w['city']}"
                )
        except Exception:
            pass

        if len(data_parts) < 2:
            # Not enough data, skip
            return {"show": False}

        # Call lightest LLM
        try:
            from providers.base import TaskType, Message

            provider, model = orchestrator.router.select_provider(
                TaskType.CHAT, prefer_light=True
            )
            prompt = (
                "You are a personal assistant. Compose a short morning briefing in Russian (3-5 sentences) "
                "based on this data: " + " | ".join(data_parts) + ". "
                "Tone: friendly, to the point. Mention pending tasks if any, weather, upcoming reminders. "
                "Do NOT use markdown headers. Use plain text with emoji where appropriate."
            )
            messages = [Message(role="user", content=prompt)]
            result = await provider.complete(messages=messages, model=model)
            text = result.content.strip()
            return {
                "show": True,
                "text": text,
                "generated_at": datetime.now().isoformat(),
            }
        except Exception as e:
            logger.warning(f"Briefing generation failed: {e}")
            return {"show": False}

    @app.post("/api/briefing/dismiss")
    async def dismiss_briefing(_=Depends(auth_dep)):
        today = datetime.now().strftime("%Y-%m-%d")
        db = await get_connection()
        try:
            await db.execute(
                "INSERT INTO app_state (key, value, updated_at) VALUES ('briefing_last_shown', ?, CURRENT_TIMESTAMP) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP",
                (today,),
            )
            await db.commit()
        finally:
            await db.close()
        return {"ok": True}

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
        if app.state.notifier:
            feed_status = await content_manager.get_feed_status()
            await app.state.notifier.send_dashboard_update(
                "feeds", {"feeds": feed_status}
            )
        return {"ok": True}

    @app.post("/api/mood")
    async def post_mood(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        try:
            score = int(body.get("score", 3))
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail="Invalid score value")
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
        text = await app.state.stt.transcribe(
            audio_bytes, filename=file.filename or "voice.webm"
        )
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
            cursor = await db.execute(
                "SELECT id FROM memories WHERE id = ?", (memory_id,)
            )
            row = await cursor.fetchone()
            if not row:
                raise HTTPException(
                    status_code=404, detail=f"Memory {memory_id} not found"
                )
            await db.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            await db.commit()
        finally:
            await db.close()
        return {"ok": True}

    @app.get("/api/memory/metrics")
    async def get_memory_metrics(_=Depends(auth_dep)):
        """Return memory system observability metrics."""
        metrics = await memory.get_metrics()
        # Add summarizer metrics if available
        if hasattr(orchestrator, "context") and hasattr(
            orchestrator.context, "summarizer"
        ):
            summarizer = orchestrator.context.summarizer
            if summarizer and hasattr(summarizer, "get_metrics"):
                metrics["summarizer"] = summarizer.get_metrics()
        return metrics

    # ── Core Memory API ───────────────────────────────────────────────────────

    @app.get("/api/core-memory")
    async def get_core_memory(_=Depends(auth_dep)):
        if not _core_memory:
            return JSONResponse(
                {"error": "Core memory not initialized"}, status_code=503
            )
        data = await _core_memory.get_all()
        return JSONResponse(data)

    @app.put("/api/core-memory/{section}/{key}")
    async def upsert_core_memory(
        section: str, key: str, request: Request, _=Depends(auth_dep)
    ):
        if not _core_memory:
            return JSONResponse(
                {"error": "Core memory not initialized"}, status_code=503
            )
        if len(key) > 200:
            return JSONResponse({"error": "key too long (max 200)"}, status_code=400)
        body = await request.json()
        value = body.get("value", "")
        if not value:
            return JSONResponse({"error": "value is required"}, status_code=400)
        if len(value) > 2000:
            return JSONResponse({"error": "value too long (max 2000)"}, status_code=400)
        result = await _core_memory.upsert(section, key, value, source="user_explicit")
        return JSONResponse({"status": "ok", "message": result})

    @app.delete("/api/core-memory/{section}/{key}")
    async def delete_core_memory(section: str, key: str, _=Depends(auth_dep)):
        if not _core_memory:
            return JSONResponse(
                {"error": "Core memory not initialized"}, status_code=503
            )
        result = await _core_memory.delete(section, key)
        return JSONResponse({"status": "ok", "message": result})

    @app.post("/api/core-memory/{section}/{key}/pin")
    async def pin_core_memory(
        section: str, key: str, request: Request, _=Depends(auth_dep)
    ):
        if not _core_memory:
            return JSONResponse(
                {"error": "Core memory not initialized"}, status_code=503
            )
        body = await request.json()
        pinned = body.get("pinned", True)
        result = await _core_memory.pin(section, key, pinned)
        return JSONResponse({"status": "ok", "message": result})

    # ── Semantic Facts API ────────────────────────────────────────────────────

    @app.get("/api/semantic-facts")
    async def search_semantic_facts(q: str = "", _=Depends(auth_dep)):
        if not _fact_store:
            return JSONResponse(
                {"error": "Fact store not initialized"}, status_code=503
            )
        if q:
            facts = await _fact_store.search_facts(q, limit=20)
        else:
            db = await get_connection()
            try:
                cursor = await db.execute(
                    "SELECT id, subject, predicate, object, confidence, access_count, created_at "
                    "FROM semantic_facts ORDER BY created_at DESC LIMIT 50"
                )
                rows = await cursor.fetchall()
                facts = [
                    {
                        "id": r[0],
                        "subject": r[1],
                        "predicate": r[2],
                        "object": r[3],
                        "confidence": r[4],
                        "access_count": r[5],
                        "created_at": r[6],
                    }
                    for r in rows
                ]
            finally:
                await db.close()
        return JSONResponse({"facts": facts})

    # ── Soul API ──────────────────────────────────────────────────────────────

    @app.get("/api/soul")
    async def get_soul(_=Depends(auth_dep)):
        if not _soul_engine:
            return JSONResponse(
                {"error": "Soul engine not initialized"}, status_code=503
            )
        data = {
            "config": _soul_engine._soul_config,
            "relationship": _soul_engine._relationship,
            "mood_trend": _soul_engine._mood_trend,
        }
        return JSONResponse(data)

    @app.get("/api/soul/reflections")
    async def get_soul_reflections(_=Depends(auth_dep)):
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT id, reflection_type, content, applied_changes, created_at "
                "FROM soul_reflections ORDER BY created_at DESC LIMIT 20"
            )
            rows = await cursor.fetchall()
            reflections = [
                {
                    "id": r[0],
                    "type": r[1],
                    "content": r[2],
                    "changes": r[3],
                    "created_at": r[4],
                }
                for r in rows
            ]
            return JSONResponse({"reflections": reflections})
        finally:
            await db.close()

    @app.post("/api/soul/reflect")
    async def trigger_soul_reflection(_=Depends(auth_dep)):
        if not _soul_engine:
            return JSONResponse(
                {"error": "Soul engine not initialized"}, status_code=503
            )
        try:
            from memory.timeline import get_timeline_stats

            stats = await get_timeline_stats("day")
            router = getattr(_soul_engine, "_router", None)
            observations = await _soul_engine.reflect(router, stats)
            if observations:
                await _soul_engine.apply_reflections(observations)
            return JSONResponse({"observations": observations})
        except Exception as e:
            return JSONResponse({"error": str(e)}, status_code=500)

    # ── Notes CRUD ────────────────────────────────────────────────────────────

    @app.post("/api/notes")
    async def post_create_note(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        title = str(body.get("title", "")).strip()
        if not title:
            raise HTTPException(status_code=400, detail="title is required")
        content = str(body.get("content", ""))
        list_name = str(body.get("list_name", "default"))
        result = await create_note(title=title, content=content, list_name=list_name)
        return {"ok": True, "result": result}

    @app.post("/api/notes/{note_id}/toggle")
    async def post_toggle_note(note_id: int, _=Depends(auth_dep)):
        result = await toggle_note(note_id)
        if "not found" in result:
            raise HTTPException(status_code=404, detail=result)
        return {"ok": True, "result": result}

    @app.put("/api/notes/{note_id}")
    async def put_update_note(note_id: int, request: Request, _=Depends(auth_dep)):
        body = await request.json()
        title = str(body.get("title", "")).strip()
        content = str(body.get("content", ""))
        result = await update_note(note_id, title=title, content=content)
        if "not found" in result:
            raise HTTPException(status_code=404, detail=result)
        return {"ok": True, "result": result}

    @app.post("/api/notes/{note_id}/archive")
    async def post_archive_note(note_id: int, _=Depends(auth_dep)):
        result = await archive_note(note_id)
        if "not found" in result:
            raise HTTPException(status_code=404, detail=result)
        return {"ok": True, "result": result}

    @app.delete("/api/notes/{note_id}")
    async def delete_note_endpoint(note_id: int, _=Depends(auth_dep)):
        result = await delete_note(note_id)
        if "not found" in result:
            raise HTTPException(status_code=404, detail=result)
        return {"ok": True, "result": result}

    # ── Prompts CRUD ──────────────────────────────────────────────────────────

    @app.get("/api/prompts")
    async def get_prompts(_=Depends(auth_dep)):
        db = await get_connection()
        try:
            cursor = await db.execute("SELECT * FROM prompts ORDER BY created_at")
            rows = await cursor.fetchall()
            cols = [d[0] for d in cursor.description]
            return {"prompts": [dict(zip(cols, row)) for row in rows]}
        finally:
            await db.close()

    @app.post("/api/prompts")
    async def post_create_prompt(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        name = str(body.get("name", "")).strip()
        if not name:
            raise HTTPException(status_code=400, detail="name is required")
        content = str(body.get("content", "")).strip()
        role = str(body.get("role", "system")).strip()
        if role not in ("system", "user", "assistant"):
            raise HTTPException(
                status_code=400, detail="role must be system|user|assistant"
            )
        prompt_id = str(uuid.uuid4())
        db = await get_connection()
        try:
            await db.execute(
                "INSERT INTO prompts (id, name, role, content, active) VALUES (?, ?, ?, ?, 1)",
                (prompt_id, name, role, content),
            )
            await db.commit()
        finally:
            await db.close()
        await orchestrator.context.refresh_custom_prompts()
        return {"ok": True, "id": prompt_id}

    @app.patch("/api/prompts/{prompt_id}")
    async def patch_prompt(prompt_id: str, request: Request, _=Depends(auth_dep)):
        body = await request.json()
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT id FROM prompts WHERE id = ?", (prompt_id,)
            )
            if not await cursor.fetchone():
                raise HTTPException(status_code=404, detail="Prompt not found")
            updates = []
            params = []
            if "name" in body:
                updates.append("name = ?")
                params.append(str(body["name"]).strip())
            if "content" in body:
                updates.append("content = ?")
                params.append(str(body["content"]))
            if "active" in body:
                updates.append("active = ?")
                params.append(int(bool(body["active"])))
            if "role" in body:
                role = str(body["role"]).strip()
                if role not in ("system", "user", "assistant"):
                    raise HTTPException(
                        status_code=400, detail="role must be system|user|assistant"
                    )
                updates.append("role = ?")
                params.append(role)
            if not updates:
                raise HTTPException(status_code=400, detail="No valid fields to update")
            params.append(prompt_id)
            await db.execute(
                f"UPDATE prompts SET {', '.join(updates)} WHERE id = ?", params
            )
            await db.commit()
        finally:
            await db.close()
        await orchestrator.context.refresh_custom_prompts()
        return {"ok": True}

    @app.delete("/api/prompts/{prompt_id}")
    async def delete_prompt_endpoint(prompt_id: str, _=Depends(auth_dep)):
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT id FROM prompts WHERE id = ?", (prompt_id,)
            )
            if not await cursor.fetchone():
                raise HTTPException(status_code=404, detail="Prompt not found")
            await db.execute("DELETE FROM prompts WHERE id = ?", (prompt_id,))
            await db.commit()
        finally:
            await db.close()
        await orchestrator.context.refresh_custom_prompts()
        return {"ok": True}

    # ── Reminders CRUD ────────────────────────────────────────────────────────

    @app.post("/api/reminders")
    async def post_create_reminder(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        text = str(body.get("text", "")).strip()
        remind_at = str(body.get("remind_at", "")).strip()
        if not text or not remind_at:
            raise HTTPException(
                status_code=400, detail="text and remind_at are required"
            )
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
            chains_light = {}
            for tt, models in getattr(provider, "MODEL_CHAINS_LIGHT", {}).items():
                tt_key = tt.value if hasattr(tt, "value") else str(tt)
                chains_light[tt_key] = models
            providers_info[name] = {
                "available": provider.is_available(),
                "on_cooldown": router._is_on_cooldown(name),
                "quota": provider.get_quota_percent(),
                "supports_tools": getattr(provider, "supports_tools", False),
                "supports_streaming": getattr(provider, "supports_streaming", False),
                "chains": chains,
                "chains_light": chains_light,
            }
        routing_info = {}
        for tt, pnames in router.ROUTING_TABLE.items():
            routing_info[tt.value if hasattr(tt, "value") else str(tt)] = pnames
        routing_light_info = {}
        for tt, pnames in router.ROUTING_TABLE_LIGHT.items():
            routing_light_info[tt.value if hasattr(tt, "value") else str(tt)] = pnames
        model_metadata = getattr(router, "_model_metadata", {})
        if not model_metadata:
            for provider in router.providers.values():
                md = getattr(provider, "model_metadata", None)
                if md:
                    model_metadata = md
                    break
        return {
            "providers": providers_info,
            "routing": routing_info,
            "routing_light": routing_light_info,
            "model_metadata": model_metadata,
        }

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

    @app.get("/api/models/config")
    async def get_models_config(_=Depends(auth_dep)):
        with open(_DEFAULT_CONFIG_PATH, "r", encoding="utf-8") as f:
            raw_yaml = f.read()
        config = reload_config()
        return {
            "raw": raw_yaml,
            "parsed": {
                "providers": config.providers,
                "routing": config.routing,
                "model_metadata": config.model_metadata,
            },
        }

    @app.post("/api/models/validate")
    async def post_models_validate(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        raw_yaml = body.get("yaml", "")
        errors = validate_config(raw_yaml)
        return {"valid": len(errors) == 0, "errors": errors}

    @app.put("/api/models/config")
    async def put_models_config(request: Request, _=Depends(auth_dep)):
        import shutil

        body = await request.json()

        if "yaml" in body:
            raw_yaml = body["yaml"]
        elif "config" in body:
            import yaml as _yaml

            raw_yaml = _yaml.dump(
                body["config"],
                default_flow_style=False,
                allow_unicode=True,
                sort_keys=False,
            )
        else:
            raise HTTPException(status_code=400, detail="Provide 'yaml' or 'config'")

        errors = validate_config(raw_yaml)
        if errors:
            raise HTTPException(status_code=422, detail={"errors": errors})

        backup_path = _DEFAULT_CONFIG_PATH + ".bak"
        shutil.copy2(_DEFAULT_CONFIG_PATH, backup_path)

        save_config(_DEFAULT_CONFIG_PATH, raw_yaml)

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

            logger.info(f"Models config saved & reloaded. Providers: {registered}")
            return {"ok": True, "providers": registered}
        except Exception as e:
            try:
                shutil.copy2(backup_path, _DEFAULT_CONFIG_PATH)
                logger.error(f"Config save failed, restored backup: {e}")
                raise HTTPException(
                    status_code=500, detail=f"Reload failed, config restored: {e}"
                )
            except HTTPException:
                raise
            except Exception as restore_err:
                logger.error(
                    f"Config save failed AND backup restore failed: {restore_err}"
                )
                raise HTTPException(
                    status_code=500,
                    detail=f"Reload failed, backup restore also failed: {e}",
                )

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
            categories[cat].append(
                {
                    "id": a.id,
                    "name": a.name,
                    "category": a.category,
                    "installed": a.installed,
                    "executable": a.executable,
                }
            )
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
                raise HTTPException(
                    status_code=404, detail=f"Executable not found: {exe_path}"
                )
            try:
                await asyncio.to_thread(subprocess.Popen, [exe_path])
            except (FileNotFoundError, OSError) as e:
                raise HTTPException(status_code=500, detail=f"Failed to launch: {e}")
        elif app_info.launch_cmd:
            # launch_cmd is a trusted string from apps.json, use shell
            try:
                await asyncio.to_thread(
                    subprocess.Popen, app_info.launch_cmd, shell=True
                )
            except (FileNotFoundError, OSError) as e:
                raise HTTPException(status_code=500, detail=f"Failed to launch: {e}")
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
            raise HTTPException(
                status_code=404, detail=f"Tool group '{group}' not found"
            )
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
            raise HTTPException(
                status_code=404, detail=f"MCP server '{name}' not found"
            )
        return {"ok": True, "name": name, "enabled": enabled}

    @app.get("/api/mcp/servers/{name}/logs")
    async def get_mcp_server_logs(name: str, _=Depends(auth_dep)):
        if not re.match(r"^[a-z0-9_-]+$", name):
            raise HTTPException(status_code=400, detail="Invalid server name")
        if not app.state.mcp_manager:
            raise HTTPException(status_code=503, detail="MCP not available")
        lines = app.state.mcp_manager.get_server_logs(name)
        return {"name": name, "lines": lines}

    @app.post("/api/mcp/servers/{name}/reload")
    async def post_mcp_reload(name: str, _=Depends(auth_dep)):
        if not re.match(r"^[a-z0-9_-]+$", name):
            raise HTTPException(status_code=400, detail="Invalid server name")
        if not app.state.mcp_manager:
            raise HTTPException(status_code=503, detail="MCP not available")
        if name not in app.state.mcp_manager._servers:
            raise HTTPException(
                status_code=404, detail=f"MCP server '{name}' not found"
            )
        ok = await app.state.mcp_manager.reload_server(name)
        if not ok:
            raise HTTPException(status_code=500, detail=f"Failed to reload '{name}'")
        return {"ok": True, "name": name}

    # ── Marketplace ────────────────────────────────────────────────────────────

    @app.get("/api/marketplace/search")
    async def marketplace_search(
        q: str = Query("", min_length=0),
        limit: int = Query(20, ge=1, le=50),
        _=Depends(auth_dep),
    ):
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
                    "name": r.name,
                    "description": r.description,
                    "registry_type": r.registry_type,
                    "package_id": r.package_id,
                    "version": r.version,
                    "transport": r.transport,
                    "env_vars": r.env_vars,
                    "repo_url": r.repo_url,
                    "source": r.source,
                    "server_name": _sanitize_name(r.package_id),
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
            from mcp_client.installer import (
                generate_server_config,
                add_server_to_yaml,
                write_env_vars,
                _sanitize_name,
            )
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
                connected, error = await app.state.mcp_manager.install_server(
                    name, config
                )
                if connected:
                    server = app.state.mcp_manager._servers.get(name)
                    if server:
                        registry = app.state.orchestrator.tools
                        for tn in server.tools:
                            tool = registry._tools.get(tn)
                            if tool:
                                tools.append(
                                    {"name": tn, "description": tool.description}
                                )
            return {
                "ok": True,
                "name": name,
                "connected": connected,
                "tools": tools,
                "error": error,
            }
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
            raise HTTPException(
                status_code=404, detail=f"Server '{name}' not found in config"
            )
        return {"ok": True, "name": name}

    # ── MCP Factory (custom server builder) ──────────────────────────────────

    @app.get("/api/mcp/factory/servers")
    async def get_factory_servers(_=Depends(auth_dep)):
        from mcp_factory.builder import _load_registry

        registry = _load_registry()
        servers = []
        for name, info in registry.items():
            servers.append(
                {
                    "name": name,
                    "description": info.get("description", ""),
                    "tools": info.get("tools", []),
                    "requirements": info.get("requirements", []),
                    "deployed": info.get("deployed", False),
                }
            )
        return {"servers": servers}

    @app.post("/api/mcp/factory/create")
    async def factory_create(request: Request, _=Depends(auth_dep)):
        from mcp_factory.builder import create_server

        body = await request.json()
        name = body.get("name", "").strip()
        description = body.get("description", "").strip()
        tools_csv = body.get("tools", "").strip()
        if not name or not description or not tools_csv:
            raise HTTPException(
                status_code=400, detail="name, description, and tools are required"
            )
        use_llm = body.get("use_llm", False)
        requirements_csv = body.get("requirements", "").strip()
        result = await create_server(
            name,
            description,
            tools_csv,
            use_llm=use_llm,
            requirements_csv=requirements_csv,
        )
        if result.startswith("Error:"):
            raise HTTPException(status_code=400, detail=result)
        return {"ok": True, "message": result, "name": name}

    @app.post("/api/mcp/factory/deploy/{name}")
    async def factory_deploy(name: str, _=Depends(auth_dep)):
        from mcp_factory.builder import deploy_server

        if not re.match(r"^[a-z][a-z0-9_-]*$", name):
            raise HTTPException(status_code=400, detail="Invalid server name")
        result = await deploy_server(name, app.state.mcp_manager)
        if result.startswith("Error:"):
            raise HTTPException(status_code=400, detail=result)
        return {"ok": True, "message": result, "name": name}

    @app.post("/api/mcp/factory/remove/{name}")
    async def factory_remove(name: str, _=Depends(auth_dep)):
        from mcp_factory.builder import remove_server

        if not re.match(r"^[a-z][a-z0-9_-]*$", name):
            raise HTTPException(status_code=400, detail="Invalid server name")
        result = await remove_server(name, app.state.mcp_manager)
        return {"ok": True, "message": result, "name": name}

    @app.get("/api/mcp/factory/code/{name}")
    async def factory_get_code(name: str, _=Depends(auth_dep)):
        from mcp_factory.builder import SERVERS_DIR

        if not re.match(r"^[a-z][a-z0-9_-]*$", name):
            raise HTTPException(status_code=400, detail="Invalid server name")
        server_py = os.path.join(SERVERS_DIR, name, "server.py")
        if not os.path.exists(server_py):
            raise HTTPException(status_code=404, detail="server.py not found")
        with open(server_py, "r", encoding="utf-8") as f:
            code = f.read()
        return {"name": name, "code": code}

    @app.put("/api/mcp/factory/code/{name}")
    async def factory_save_code(name: str, request: Request, _=Depends(auth_dep)):
        from mcp_factory.builder import SERVERS_DIR

        if not re.match(r"^[a-z][a-z0-9_-]*$", name):
            raise HTTPException(status_code=400, detail="Invalid server name")
        body = await request.json()
        code = body.get("code", "")
        if not code.strip():
            raise HTTPException(status_code=400, detail="Empty code")
        server_py = os.path.join(SERVERS_DIR, name, "server.py")
        if not os.path.exists(os.path.dirname(server_py)):
            raise HTTPException(status_code=404, detail="Server directory not found")
        with open(server_py, "w", encoding="utf-8") as f:
            f.write(code)
        return {"ok": True, "name": name}

    @app.post("/api/mcp/factory/validate/{name}")
    async def factory_validate(name: str, request: Request, _=Depends(auth_dep)):
        from mcp_factory.builder import validate_server

        if not re.match(r"^[a-z][a-z0-9_-]*$", name):
            raise HTTPException(status_code=400, detail="Invalid server name")
        body = {}
        try:
            body = await request.json()
        except Exception:
            pass
        runtime = bool(body.get("runtime", False))
        result = await validate_server(name, runtime=runtime)
        return {
            "ok": result["ok"],
            "message": result["message"],
            "steps": result.get("steps", []),
            "name": name,
        }

    @app.post("/api/mcp/factory/redeploy/{name}")
    async def factory_redeploy(name: str, _=Depends(auth_dep)):
        from mcp_factory.builder import redeploy_server

        if not re.match(r"^[a-z][a-z0-9_-]*$", name):
            raise HTTPException(status_code=400, detail="Invalid server name")
        result = await redeploy_server(name, app.state.mcp_manager)
        if result.startswith("Error:"):
            raise HTTPException(status_code=400, detail=result)
        return {"ok": True, "message": result, "name": name}

    @app.get("/api/mcp/factory/requirements/{name}")
    async def factory_get_requirements(name: str, _=Depends(auth_dep)):
        from mcp_factory.builder import get_server_requirements

        if not re.match(r"^[a-z][a-z0-9_-]*$", name):
            raise HTTPException(status_code=400, detail="Invalid server name")
        reqs = get_server_requirements(name)
        return {"name": name, "requirements": reqs}

    @app.put("/api/mcp/factory/requirements/{name}")
    async def factory_set_requirements(
        name: str, request: Request, _=Depends(auth_dep)
    ):
        from mcp_factory.builder import update_server_requirements, invalidate_pip_cache

        if not re.match(r"^[a-z][a-z0-9_-]*$", name):
            raise HTTPException(status_code=400, detail="Invalid server name")
        body = await request.json()
        reqs = body.get("requirements", [])
        if isinstance(reqs, str):
            reqs = [r.strip() for r in reqs.split(",") if r.strip()]
        result = update_server_requirements(name, reqs)
        if result.startswith("Error:"):
            raise HTTPException(status_code=400, detail=result)
        # Invalidate pip cache so next deploy/redeploy will re-install
        invalidate_pip_cache(name)
        return {"ok": True, "message": result, "name": name, "requirements": reqs}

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
            cursor = await db.execute(
                "SELECT id FROM monitor_alerts WHERE id = ?", (alert_id,)
            )
            row = await cursor.fetchone()
            if not row:
                raise HTTPException(
                    status_code=404, detail=f"Alert {alert_id} not found"
                )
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
        level = None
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
        return {"success": True, "level": level}

    @app.post("/api/media")
    async def media_control_endpoint(request: Request, _=Depends(auth_dep)):
        try:
            import pyautogui
        except ImportError:
            raise HTTPException(status_code=503, detail="pyautogui not installed")
        body = await request.json()
        action = body.get("action", "")
        key_map = {
            "play": "playpause",
            "pause": "playpause",
            "next": "nexttrack",
            "previous": "prevtrack",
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

    @app.post("/api/tts/stream")
    async def post_tts_stream(request: Request, _=Depends(auth_dep)):
        if not app.state.tts:
            raise HTTPException(status_code=503, detail="TTS not available")
        body = await request.json()
        text = str(body.get("text", "")).strip()
        if not text:
            raise HTTPException(status_code=400, detail="text is required")

        async def generate():
            chunk_index = 0
            async for audio_chunk in app.state.tts.stream_tts(text):
                payload = json.dumps(
                    {
                        "index": chunk_index,
                        "audio": base64.b64encode(audio_chunk).decode(),
                    }
                )
                yield f"data: {payload}\n\n"
                chunk_index += 1
            yield "data: [DONE]\n\n"

        return StreamingResponse(generate(), media_type="text/event-stream")

    # ── Image analysis ────────────────────────────────────────────────────────

    @app.post("/api/chat/image")
    async def post_chat_image(
        file: UploadFile = File(...), caption: str = Form(""), _=Depends(auth_dep)
    ):
        allowed_mime = {"image/jpeg", "image/png", "image/gif", "image/webp"}
        if file.content_type not in allowed_mime:
            raise HTTPException(
                status_code=415, detail=f"Unsupported image type: {file.content_type}"
            )
        image_bytes = await file.read()
        if len(image_bytes) > 10 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="File too large (max 10MB)")
        b64 = base64.b64encode(image_bytes).decode()
        mime = file.content_type
        content = [
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
            {"type": "text", "text": caption or "What's in this image?"},
        ]
        sm = app.state.session_manager
        session_id = None
        if sm:
            session_id = await sm.create_session()
            await sm.add_message(session_id, "user", caption or "What's in this image?")
        response = await orchestrator.process_message(content)
        if sm and session_id:
            await sm.add_message(session_id, "assistant", response)
        return {"response": response}

    # ── Architecture ──────────────────────────────────────────────────────────

    _arch_cache: dict = {"ts": 0.0, "data": None}

    def _count_loc_files(
        dir_path: str, extensions: tuple = (".py",)
    ) -> tuple[int, int]:
        loc = 0
        files = 0
        if not os.path.isdir(dir_path):
            return 0, 0
        for root, _, filenames in os.walk(dir_path):
            for fname in filenames:
                if any(fname.endswith(ext) for ext in extensions):
                    files += 1
                    try:
                        with open(
                            os.path.join(root, fname), encoding="utf-8", errors="ignore"
                        ) as f:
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
                            with open(
                                os.path.join(r, fn), encoding="utf-8", errors="ignore"
                            ) as f:
                                count += sum(
                                    1 for ln in f if ln.lstrip().startswith("class ")
                                )
                        except OSError:
                            pass
            return count

        nodes = [
            {
                "id": "core",
                "label": "Core",
                "group": "engine",
                "metrics": {
                    "loc": core_loc,
                    "files": core_files,
                    "classes": count_classes("core"),
                },
                "status": "healthy",
                "description": "ReAct orchestrator loop, multi-step planner, parallel sub-agents, context management, LLM router",
                "icon": "⚙️",
                "x_hint": 0.5,
                "y_hint": 0.3,
            },
            {
                "id": "providers",
                "label": "Providers",
                "group": "engine",
                "metrics": {
                    "loc": prov_loc,
                    "files": prov_files,
                    "classes": count_classes("providers"),
                },
                "status": "healthy",
                "description": "Multi-provider LLM abstraction: Anthropic, Gemini, OpenAI-compatible (Groq, Cerebras, OpenRouter). Config-driven routing and failover.",
                "icon": "🤖",
                "x_hint": 0.7,
                "y_hint": 0.2,
            },
            {
                "id": "tools",
                "label": "Tools",
                "group": "capabilities",
                "metrics": {
                    "loc": tools_loc,
                    "files": tools_files,
                    "classes": count_classes("tools"),
                },
                "status": "healthy",
                "description": "50+ LLM-callable async tools: PC control, file management, shell, notes, reminders, window management. Group-based filtering.",
                "icon": "🛠",
                "x_hint": 0.3,
                "y_hint": 0.5,
            },
            {
                "id": "audio",
                "label": "Audio",
                "group": "capabilities",
                "metrics": {
                    "loc": audio_loc,
                    "files": audio_files,
                    "classes": count_classes("audio"),
                },
                "status": "needs_work",
                "description": "STT via Groq Whisper / Speechmatics. TTS via edge-tts and ElevenLabs.",
                "icon": "🎙",
                "x_hint": 0.2,
                "y_hint": 0.3,
            },
            {
                "id": "memory",
                "label": "Memory",
                "group": "data",
                "metrics": {
                    "loc": mem_loc,
                    "files": mem_files,
                    "classes": count_classes("memory"),
                },
                "status": "healthy",
                "description": "SQLite + FTS5 memory store. Non-destructive summarization, TTL/LFU eviction, fact store, observability metrics.",
                "icon": "🧠",
                "x_hint": 0.5,
                "y_hint": 0.7,
            },
            {
                "id": "interfaces",
                "label": "Interfaces",
                "group": "interface",
                "metrics": {
                    "loc": iface_loc,
                    "files": iface_files,
                    "classes": count_classes("interfaces"),
                },
                "status": "healthy",
                "description": "FastAPI web server (REST + WebSocket streaming), Telegram alert bot, WebSocket notification broadcaster.",
                "icon": "🌐",
                "x_hint": 0.8,
                "y_hint": 0.5,
            },
            {
                "id": "symbiont",
                "label": "Symbiont",
                "group": "intelligence",
                "metrics": {
                    "loc": sym_loc,
                    "files": sym_files,
                    "classes": count_classes("symbiont"),
                },
                "status": "healthy",
                "description": "Background intelligence: 3 monitors (system/crypto/news), habit tracker, LLM morning briefing, 9 content feed sources.",
                "icon": "🔮",
                "x_hint": 0.2,
                "y_hint": 0.7,
            },
            {
                "id": "scheduler",
                "label": "Scheduler",
                "group": "intelligence",
                "metrics": {
                    "loc": sched_loc,
                    "files": sched_files,
                    "classes": count_classes("scheduler"),
                    **_get_scheduler_runtime_metrics(),
                },
                "status": _get_scheduler_status(),
                "description": "APScheduler-driven jobs: feed polling, reminder delivery, mood check, morning briefing trigger.",
                "icon": "⏰",
                "x_hint": 0.1,
                "y_hint": 0.5,
            },
            {
                "id": "mcp_client",
                "label": "MCP Client",
                "group": "capabilities",
                "metrics": {
                    "loc": mcp_loc,
                    "files": mcp_files,
                    "classes": count_classes("mcp_client"),
                },
                "status": "healthy",
                "description": "Model Context Protocol client — connects to external MCP servers, auto-discovers and registers their tools as toggleable groups.",
                "icon": "🔌",
                "x_hint": 0.15,
                "y_hint": 0.15,
            },
            {
                "id": "web",
                "label": "Web UI",
                "group": "interface",
                "metrics": {"loc": web_loc, "files": web_files, "classes": 0},
                "status": "healthy",
                "description": "Vanilla JS SPA — dark glassmorphism theme. IIFE modules: NexusChat, NexusDashboard, NexusAPI, NexusApp. Markdown via marked.js + DOMPurify.",
                "icon": "🖥",
                "x_hint": 0.95,
                "y_hint": 0.3,
            },
            {
                "id": "cli",
                "label": "CLI",
                "group": "interface",
                "metrics": {
                    "loc": cli_loc,
                    "files": cli_files,
                    "classes": count_classes("cli"),
                },
                "status": "healthy",
                "description": "Rich-based TUI (Textual), startup display, setup commands for API keys and configuration.",
                "icon": "💻",
                "x_hint": 0.95,
                "y_hint": 0.7,
            },
            {
                "id": "data",
                "label": "Config & Data",
                "group": "data",
                "metrics": {"loc": data_loc, "files": data_files, "classes": 0},
                "status": "healthy",
                "description": "models.yaml (all LLM routing config), mcp_servers.yaml, apps.json, nexus.db (SQLite). Single source of truth for provider/model config.",
                "icon": "📊",
                "x_hint": 0.5,
                "y_hint": 0.9,
            },
            {
                "id": "utils",
                "label": "Utils",
                "group": "engine",
                "metrics": {
                    "loc": utils_loc,
                    "files": utils_files,
                    "classes": count_classes("utils"),
                },
                "status": "healthy",
                "description": "Shared utilities: output formatting, RU→EN translator (Google Translate) to reduce LLM tokenization cost on Cyrillic input.",
                "icon": "🧰",
                "x_hint": 0.65,
                "y_hint": 0.5,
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
            {
                "source": "mcp_client",
                "target": "data",
                "label": "reads mcp_servers.yaml",
            },
            # scheduler triggers
            {"source": "scheduler", "target": "symbiont", "label": "triggers briefing"},
            {"source": "scheduler", "target": "interfaces", "label": "sends alerts"},
            # memory summarizer
            {"source": "memory", "target": "providers", "label": "LLM summarization"},
        ]

        # Fetch improvements from DB, grouped by module_id
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT id, module_id, title, description, priority, effort, category, status, source, created_at, updated_at "
                "FROM improvement_plans ORDER BY module_id, id"
            )
            rows = await cursor.fetchall()
            cols = [d[0] for d in cursor.description]
            db_items = [dict(zip(cols, row)) for row in rows]
        finally:
            await db.close()

        # Group by module_id matching existing format
        grouped: dict[str, list] = {}
        for item in db_items:
            mid = item["module_id"]
            if mid not in grouped:
                grouped[mid] = []
            grouped[mid].append(item)

        improvements = [
            {"module": mid, "items": items} for mid, items in grouped.items()
        ]

        result = {"nodes": nodes, "edges": edges, "improvements": improvements}
        _arch_cache["ts"] = now
        _arch_cache["data"] = result
        return result

    @app.get("/api/architecture/improvements")
    async def get_improvements(module_id: str = Query(None), _=Depends(auth_dep)):
        db = await get_connection()
        try:
            if module_id:
                cursor = await db.execute(
                    "SELECT * FROM improvement_plans WHERE module_id = ? ORDER BY id",
                    (module_id,),
                )
            else:
                cursor = await db.execute(
                    "SELECT * FROM improvement_plans ORDER BY module_id, id"
                )
            rows = await cursor.fetchall()
            cols = [d[0] for d in cursor.description]
            return {"improvements": [dict(zip(cols, row)) for row in rows]}
        finally:
            await db.close()

    @app.get("/api/architecture/improvements/{module_id}")
    async def get_improvements_by_module(module_id: str, _=Depends(auth_dep)):
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT * FROM improvement_plans WHERE module_id = ? ORDER BY id",
                (module_id,),
            )
            rows = await cursor.fetchall()
            cols = [d[0] for d in cursor.description]
            return {"improvements": [dict(zip(cols, row)) for row in rows]}
        finally:
            await db.close()

    @app.patch("/api/architecture/improvements/{improvement_id}")
    async def patch_improvement(
        improvement_id: int, request: Request, _=Depends(auth_dep)
    ):
        body = await request.json()
        allowed = {"status", "priority", "effort"}
        updates = {k: v for k, v in body.items() if k in allowed}
        if not updates:
            raise HTTPException(status_code=400, detail="No valid fields to update")
        updates["updated_at"] = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        values = list(updates.values()) + [improvement_id]
        db = await get_connection()
        try:
            await db.execute(
                f"UPDATE improvement_plans SET {set_clause} WHERE id = ?",
                values,
            )
            await db.commit()
            cursor = await db.execute(
                "SELECT * FROM improvement_plans WHERE id = ?", (improvement_id,)
            )
            row = await cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Not found")
            cols = [d[0] for d in cursor.description]
            _arch_cache["ts"] = 0
            return {"ok": True, "improvement": dict(zip(cols, row))}
        finally:
            await db.close()

    @app.delete("/api/architecture/improvements/{improvement_id}")
    async def delete_improvement(improvement_id: int, _=Depends(auth_dep)):
        db = await get_connection()
        try:
            cursor = await db.execute(
                "DELETE FROM improvement_plans WHERE id = ?", (improvement_id,)
            )
            await db.commit()
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="Not found")
            _arch_cache["ts"] = 0
            return {"ok": True}
        finally:
            await db.close()

    _ARCH_MODULE_DIRS = {
        "core": ("core", (".py",)),
        "providers": ("providers", (".py",)),
        "tools": ("tools", (".py",)),
        "audio": ("audio", (".py",)),
        "memory": ("memory", (".py",)),
        "interfaces": ("interfaces", (".py",)),
        "symbiont": ("symbiont", (".py",)),
        "scheduler": ("scheduler", (".py",)),
        "mcp_client": ("mcp_client", (".py",)),
        "web": ("web", (".js", ".css", ".html")),
        "cli": ("cli", (".py",)),
        "data": ("data", (".yaml", ".json")),
        "utils": ("utils", (".py",)),
    }

    @app.post("/api/architecture/research/{module_id}")
    async def research_module(module_id: str, _=Depends(auth_dep)):
        if module_id not in _ARCH_MODULE_DIRS:
            raise HTTPException(status_code=404, detail="Unknown module")

        router = app.state.orchestrator.router
        result = router.select_provider(TaskType.CHAT, prefer_light=False)
        if not result:
            return JSONResponse({"error": "No provider available"}, status_code=503)

        provider, model = result
        arch_root = os.path.dirname(os.path.dirname(__file__))
        subdir, exts = _ARCH_MODULE_DIRS[module_id]
        module_path = os.path.join(arch_root, subdir)

        # Read source files, limited to ~15K chars
        source_parts = []
        total_chars = 0
        MAX_CHARS = 15000
        if os.path.isdir(module_path):
            for dirpath, _, filenames in os.walk(module_path):
                for fname in filenames:
                    if (
                        any(fname.endswith(ext) for ext in exts)
                        and total_chars < MAX_CHARS
                    ):
                        fpath = os.path.join(dirpath, fname)
                        rel = os.path.relpath(fpath, arch_root)
                        try:
                            with open(fpath, encoding="utf-8", errors="ignore") as f:
                                content = f.read(MAX_CHARS - total_chars)
                            source_parts.append(f"### {rel}\n{content}")
                            total_chars += len(content)
                        except OSError:
                            pass

        source_code = (
            "\n\n".join(source_parts) if source_parts else "(no source files found)"
        )

        system_msg = (
            "You are a senior software architect analyzing a Python/JS module. "
            "Find concrete, actionable improvements. "
            "Return ONLY a JSON array (no markdown, no extra text) with 3-7 items, each: "
            '{"title": str, "description": str, "priority": "high"|"medium"|"low", '
            '"effort": "high"|"medium"|"low", "category": "feature"|"fix"|"optimization"|"security"|"quality"|"ux"|"architecture"|"reliability"|"devex"|"observability"}'
        )
        user_msg = f"Module: {module_id}\n\nSource code:\n{source_code}"

        messages = [
            Message(role="system", content=system_msg),
            Message(role="user", content=user_msg),
        ]

        try:
            completion = await provider.complete(messages, model)
            raw = completion.content.strip()
            # Extract JSON array from markdown code blocks if present
            match = re.search(r"```(?:json)?\s*(\[[\s\S]*?\])\s*```", raw)
            if match:
                raw = match.group(1)
            else:
                # Try to find a bare JSON array
                arr_match = re.search(r"\[[\s\S]*\]", raw)
                if arr_match:
                    raw = arr_match.group(0)
            items = json.loads(raw)
        except Exception as e:
            logger.error(f"Research LLM error for {module_id}: {e}")
            return JSONResponse({"error": f"LLM analysis failed: {e}"}, status_code=500)

        if not isinstance(items, list):
            return JSONResponse(
                {"error": "LLM returned unexpected format"}, status_code=500
            )

        db = await get_connection()
        try:
            now_str = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
            saved = []
            for item in items:
                if not isinstance(item, dict) or not item.get("title"):
                    continue
                cursor = await db.execute(
                    "INSERT INTO improvement_plans (module_id, title, description, priority, effort, category, status, source, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'pending', 'ai', ?, ?)",
                    (
                        module_id,
                        item.get("title", "")[:255],
                        item.get("description", ""),
                        item.get("priority", "medium"),
                        item.get("effort", "medium"),
                        item.get("category", "feature"),
                        now_str,
                        now_str,
                    ),
                )
                await db.commit()
                row_cursor = await db.execute(
                    "SELECT * FROM improvement_plans WHERE id = ?", (cursor.lastrowid,)
                )
                row = await row_cursor.fetchone()
                if row:
                    cols = [d[0] for d in row_cursor.description]
                    saved.append(dict(zip(cols, row)))
        finally:
            await db.close()

        # Invalidate arch cache so next GET /api/architecture returns fresh improvements
        _arch_cache["ts"] = 0

        return {"ok": True, "improvements": saved}

    # ── Macros CRUD ─────────────────────────────────────────────────────────

    @app.get("/api/macros")
    async def get_macros(_=Depends(auth_dep)):
        db = await get_connection()
        try:
            cursor = await db.execute("SELECT * FROM macros ORDER BY created_at DESC")
            rows = await cursor.fetchall()
            cols = [d[0] for d in cursor.description]
            macros = []
            for row in rows:
                m = dict(zip(cols, row))
                m["actions"] = json.loads(m.get("actions") or "[]")
                m["active"] = bool(m.get("active", 1))
                macros.append(m)
            return {"macros": macros}
        finally:
            await db.close()

    @app.post("/api/macros")
    async def post_create_macro(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        name = str(body.get("name", "")).strip()
        if not name:
            raise HTTPException(status_code=400, detail="name is required")
        macro_id = str(uuid.uuid4())[:8]
        trigger = str(body.get("trigger_phrase", "")).strip()
        actions = body.get("actions", [])
        active = 1 if body.get("active", True) else 0
        db = await get_connection()
        try:
            await db.execute(
                "INSERT INTO macros (id, name, trigger_phrase, actions, active) VALUES (?, ?, ?, ?, ?)",
                (macro_id, name, trigger, json.dumps(actions), active),
            )
            await db.commit()
            return {"ok": True, "id": macro_id}
        finally:
            await db.close()

    @app.patch("/api/macros/{macro_id}")
    async def patch_macro(macro_id: str, request: Request, _=Depends(auth_dep)):
        body = await request.json()
        db = await get_connection()
        try:
            cursor = await db.execute("SELECT id FROM macros WHERE id = ?", (macro_id,))
            if not await cursor.fetchone():
                raise HTTPException(status_code=404, detail="Macro not found")
            fields = []
            values = []
            for key in ("name", "trigger_phrase", "active"):
                if key in body:
                    val = body[key]
                    if key == "active":
                        val = 1 if val else 0
                    fields.append(f"{key} = ?")
                    values.append(val)
            if "actions" in body:
                fields.append("actions = ?")
                values.append(json.dumps(body["actions"]))
            if fields:
                fields.append("updated_at = ?")
                values.append(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                values.append(macro_id)
                await db.execute(
                    f"UPDATE macros SET {', '.join(fields)} WHERE id = ?", values
                )
                await db.commit()
            return {"ok": True}
        finally:
            await db.close()

    @app.delete("/api/macros/{macro_id}")
    async def delete_macro(macro_id: str, _=Depends(auth_dep)):
        db = await get_connection()
        try:
            cursor = await db.execute("DELETE FROM macros WHERE id = ?", (macro_id,))
            await db.commit()
            if cursor.rowcount == 0:
                raise HTTPException(status_code=404, detail="Macro not found")
            return {"ok": True}
        finally:
            await db.close()

    @app.post("/api/macros/{macro_id}/execute")
    async def execute_macro(macro_id: str, _=Depends(auth_dep)):
        db = await get_connection()
        try:
            cursor = await db.execute("SELECT * FROM macros WHERE id = ?", (macro_id,))
            row = await cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Macro not found")
            cols = [d[0] for d in cursor.description]
            macro = dict(zip(cols, row))
        finally:
            await db.close()

        actions = json.loads(macro.get("actions") or "[]")
        results = []
        for action in actions:
            atype = action.get("type", "")
            param = (
                action.get("param", "")
                or action.get("url", "")
                or action.get("content", "")
                or action.get("app", "")
                or action.get("message", "")
            )
            try:
                if atype == "open_url":
                    await asyncio.to_thread(webbrowser.open, param)
                    results.append({"type": atype, "ok": True})
                elif atype == "send_message":
                    if param and orchestrator:
                        resp = await orchestrator.process_message(param)
                        results.append({"type": atype, "ok": True, "response": resp})
                    else:
                        results.append(
                            {"type": atype, "ok": False, "error": "empty content"}
                        )
                elif atype == "launch_app":
                    if app.state.app_db:
                        app_info = app.state.app_db.find_app(param)
                        if app_info and app_info.installed and app_info.installed_path:
                            try:
                                await asyncio.to_thread(
                                    subprocess.Popen, [app_info.installed_path]
                                )
                                results.append(
                                    {"type": atype, "ok": True, "name": app_info.name}
                                )
                            except (FileNotFoundError, OSError) as e:
                                results.append(
                                    {
                                        "type": atype,
                                        "ok": False,
                                        "error": f"Failed to launch: {e}",
                                    }
                                )
                        elif app_info and app_info.launch_cmd:
                            try:
                                await asyncio.to_thread(
                                    subprocess.Popen, app_info.launch_cmd, shell=True
                                )
                                results.append(
                                    {"type": atype, "ok": True, "name": app_info.name}
                                )
                            except (FileNotFoundError, OSError) as e:
                                results.append(
                                    {
                                        "type": atype,
                                        "ok": False,
                                        "error": f"Failed to launch: {e}",
                                    }
                                )
                        else:
                            results.append(
                                {
                                    "type": atype,
                                    "ok": False,
                                    "error": f"App '{param}' not found or not installed",
                                }
                            )
                    else:
                        results.append(
                            {
                                "type": atype,
                                "ok": False,
                                "error": "App database not available",
                            }
                        )
                elif atype == "notify":
                    if notifier and param:
                        await notifier.send_web_only(param)
                    results.append({"type": atype, "ok": True})
                else:
                    results.append(
                        {
                            "type": atype,
                            "ok": False,
                            "error": f"Unknown action type: {atype}",
                        }
                    )
            except Exception as e:
                results.append({"type": atype, "ok": False, "error": str(e)})
        return {"ok": True, "results": results, "name": macro.get("name", "")}

    # ── Budget endpoints ──────────────────────────────────────────────────────

    @app.get("/api/budget/stats")
    async def get_budget_stats(_=Depends(auth_dep)):
        return JSONResponse(await budget_module.get_budget_stats())

    @app.get("/api/budget/limits")
    async def get_budget_limits(_=Depends(auth_dep)):
        return JSONResponse(await budget_module.get_budget_limits())

    @app.post("/api/budget/limits")
    async def set_budget_limit(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        provider = body.get("provider")
        if not provider:
            raise HTTPException(status_code=400, detail="provider is required")
        await budget_module.set_budget_limit(
            provider,
            float(body.get("day_limit_usd", 0.0)),
            float(body.get("month_limit_usd", 0.0)),
        )
        return {"ok": True}

    # ── Budget monitor background task ────────────────────────────────────────

    async def _budget_monitor():
        while True:
            await asyncio.sleep(300)
            try:
                alerts = await budget_module.check_budget_alerts()
                has_alert = False
                for alert in alerts:
                    if app.state.notifier:
                        await app.state.notifier.send_event("budget_alert", alert)
                        has_alert = True
                if has_alert and app.state.notifier:
                    stats = await budget_module.get_budget_stats()
                    await app.state.notifier.send_dashboard_update("budget", stats)
            except Exception as e:
                logger.warning(f"Budget monitor error: {e}")

    @app.on_event("startup")
    async def _start_budget_monitor():
        asyncio.ensure_future(_budget_monitor())

    # ── Copilot (inline AI assistant for notes/prompts) ─────────────────────

    @app.post("/api/copilot")
    async def copilot_complete(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        context_type = body.get("context_type", "note")
        full_text = body.get("full_text", "")
        cursor_position = body.get("cursor_position", len(full_text))
        instruction = body.get("instruction", "")

        text_before = full_text[:cursor_position]

        # Build system + user messages based on mode
        if context_type == "prompt" and instruction == "clearer":
            system = "You are a prompt engineering expert. Make this prompt clearer, more specific, and more effective. Return ONLY the improved prompt text, no explanations. Keep the original language."
            user_msg = full_text
        elif context_type == "prompt" and instruction == "add_examples":
            system = "You are a prompt engineering expert. Add 2-3 relevant examples to this prompt. Return ONLY the full prompt with examples, no explanations. Keep the original language."
            user_msg = full_text
        elif context_type == "prompt" and instruction == "json_output":
            system = "You are a prompt engineering expert. Rewrite this prompt to explicitly request JSON output, including a schema. Return ONLY the rewritten prompt, no explanations. Keep the original language."
            user_msg = full_text
        elif instruction == "improve":
            system = "You are a writing assistant. Rewrite the text to be clearer and better structured. Return ONLY the improved text, no explanations. Keep the original language."
            user_msg = full_text
        elif instruction == "shorter":
            system = "You are a writing assistant. Make the text significantly shorter, preserving key meaning. Return ONLY the shortened text, no explanations. Keep the original language."
            user_msg = full_text
        elif instruction == "expand":
            system = "You are a writing assistant. Expand the text with more detail and depth. Return ONLY the expanded text, no explanations. Keep the original language."
            user_msg = full_text
        elif instruction:
            system = "You are a writing assistant. Follow the instruction about the given text. Return ONLY the result, no explanations. Keep the original language."
            user_msg = f"Text:\n{full_text}\n\nInstruction: {instruction}"
        else:
            stripped = text_before.rstrip()
            if not stripped:
                system = "You are a writing assistant. The document is empty. Write a short starting paragraph. Keep the language of the context_type hint."
                user_msg = f"Context: {context_type}"
            elif stripped[-1] not in ".!?:;»\"')]\n":
                system = "You are a writing assistant. Continue the text naturally from where it left off. Write 1-3 sentences. Return ONLY the continuation, no explanations. Match the language and style."
                user_msg = text_before
            else:
                system = "You are a writing assistant. Suggest the next logical thought or paragraph. Write 1-3 sentences. Return ONLY the new text, no explanations. Match the language and style."
                user_msg = text_before

        router = app.state.orchestrator.router
        result = router.select_provider(TaskType.CHAT, prefer_light=True)
        if not result:
            return JSONResponse({"error": "No provider available"}, status_code=503)

        provider, model = result
        messages = [
            Message(role="system", content=system),
            Message(role="user", content=user_msg),
        ]

        async def generate():
            try:
                if provider.supports_streaming:
                    async for chunk in provider.stream(messages, model):
                        yield f"data: {json.dumps({'text': chunk})}\n\n"
                else:
                    completion = await provider.complete(messages, model)
                    yield f"data: {json.dumps({'text': completion.content})}\n\n"
                yield "data: [DONE]\n\n"
            except Exception as e:
                logger.error(f"Copilot error: {e}")
                yield f"data: {json.dumps({'error': str(e)})}\n\n"

        return StreamingResponse(generate(), media_type="text/event-stream")

    @app.get("/api/copilot/suggestions")
    async def copilot_suggestions(_=Depends(auth_dep)):
        se = app.state.symbiont_engine
        if not se or not hasattr(se, "habit_tracker") or not se.habit_tracker:
            return {"suggestions": []}

        hour = datetime.now().hour

        def _time_slot(h):
            if 5 <= h < 12:
                return "morning"
            if 12 <= h < 17:
                return "afternoon"
            if 17 <= h < 22:
                return "evening"
            return "night"

        slot = _time_slot(hour)
        cache = se.habit_tracker._cache

        SLOT_SUGGESTIONS = {
            "morning": [
                (
                    "morning_crypto",
                    "Ты часто проверяешь крипту по утрам",
                    "send_message",
                    "Покажи курс BTC",
                ),
                (
                    "morning_weather",
                    "Ты часто смотришь погоду по утрам",
                    "send_message",
                    "Какая сегодня погода?",
                ),
                (
                    "morning_notes",
                    "Ты часто проверяешь задачи по утрам",
                    "send_message",
                    "Покажи мои задачи",
                ),
            ],
            "afternoon": [
                (
                    "afternoon_code",
                    "Ты часто работаешь с кодом днём",
                    "send_message",
                    "Помоги с кодом",
                ),
                (
                    "afternoon_web",
                    "Ты часто ищешь информацию днём",
                    "send_message",
                    "Найди что-нибудь",
                ),
            ],
            "evening": [
                (
                    "evening_news",
                    "Ты часто читаешь новости вечером",
                    "send_message",
                    "Что нового в мире?",
                ),
                (
                    "evening_crypto",
                    "Ты часто проверяешь крипту вечером",
                    "send_message",
                    "Покажи курс крипты",
                ),
            ],
            "night": [
                (
                    "night_notes",
                    "Ты часто делаешь заметки ночью",
                    "send_message",
                    "Добавь заметку",
                ),
            ],
        }

        results = []
        for pattern_key, text, action_type, action_payload in SLOT_SUGGESTIONS.get(
            slot, []
        ):
            entry = cache.get(f"{slot}_{pattern_key.split('_', 1)[1]}")
            if entry and entry["confidence"] >= 0.3:
                results.append(
                    {
                        "text": text,
                        "action_type": action_type,
                        "action_payload": action_payload,
                    }
                )
            if len(results) >= 2:
                break

        return {"suggestions": results}

    @app.get("/api/copilot/quick-actions")
    async def copilot_quick_actions(_=Depends(auth_dep)):
        hour = datetime.now().hour

        def _time_slot(h):
            if 5 <= h < 12:
                return "morning"
            if 12 <= h < 17:
                return "afternoon"
            if 17 <= h < 22:
                return "evening"
            return "night"

        slot = _time_slot(hour)

        BASE_ACTIONS = {
            "morning": [
                {"label": "Погода", "message": "Какая сегодня погода?", "icon": ""},
                {
                    "label": "Задачи",
                    "message": "Покажи мои задачи на сегодня",
                    "icon": "",
                },
                {"label": "Крипто", "message": "Покажи курс BTC и ETH", "icon": ""},
            ],
            "afternoon": [
                {"label": "Погода", "message": "Какая сейчас погода?", "icon": ""},
                {"label": "Новости", "message": "Последние новости", "icon": ""},
                {
                    "label": "Система",
                    "message": "Как чувствует себя система?",
                    "icon": "",
                },
            ],
            "evening": [
                {"label": "Новости", "message": "Что нового за сегодня?", "icon": ""},
                {"label": "Крипто", "message": "Покажи курс крипты", "icon": ""},
                {"label": "Заметки", "message": "Покажи мои заметки", "icon": ""},
            ],
            "night": [
                {"label": "Заметки", "message": "Покажи последние заметки", "icon": ""},
                {"label": "Система", "message": "Статус системы", "icon": ""},
            ],
        }

        se = app.state.symbiont_engine
        actions = list(BASE_ACTIONS.get(slot, BASE_ACTIONS["afternoon"]))

        if se and hasattr(se, "habit_tracker") and se.habit_tracker:
            cache = se.habit_tracker._cache
            topic_map = {
                "crypto": {
                    "label": "Крипто",
                    "message": "Покажи курс BTC и ETH",
                    "icon": "",
                },
                "weather": {"label": "Погода", "message": "Какая погода?", "icon": ""},
                "news": {
                    "label": "Новости",
                    "message": "Последние новости",
                    "icon": "",
                },
                "code": {"label": "Код", "message": "Помоги с кодом", "icon": ""},
                "notes": {
                    "label": "Заметки",
                    "message": "Покажи мои заметки",
                    "icon": "",
                },
            }
            existing_labels = {a["label"] for a in actions}
            for topic, btn in topic_map.items():
                entry = cache.get(f"{slot}_{topic}")
                if (
                    entry
                    and entry["confidence"] >= 0.4
                    and btn["label"] not in existing_labels
                ):
                    actions.insert(0, btn)
                    existing_labels.add(btn["label"])
                    if len(actions) >= 4:
                        break

        return {"actions": actions[:4]}

    # ── Knowledge graph endpoints ─────────────────────────────────────────────

    @app.get("/api/graph")
    async def get_graph(_=Depends(auth_dep)):
        links = await get_graph_data()

        db = await get_connection()
        try:
            cursor = await db.execute("SELECT id, name, created_at FROM sessions")
            sessions = await cursor.fetchall()
            cursor = await db.execute(
                "SELECT id, title, created_at FROM notes WHERE is_done=0 OR is_done IS NULL LIMIT 200"
            )
            notes = await cursor.fetchall()
        finally:
            await db.close()

        node_map = {}
        for s in sessions:
            nid = f"session_{s[0]}"
            node_map[nid] = {
                "id": nid,
                "type": "session",
                "label": s[1] or "Unnamed",
                "created_at": s[2],
                "connections": 0,
            }
        for n in notes:
            nid = f"note_{n[0]}"
            node_map[nid] = {
                "id": nid,
                "type": "note",
                "label": n[1] or "Untitled",
                "created_at": n[2],
                "connections": 0,
            }

        edges = []
        for link in links:
            src = f"{link['source_type']}_{link['source_id']}"
            tgt = f"{link['target_type']}_{link['target_id']}"
            if link["target_type"] == "topic" and tgt not in node_map:
                node_map[tgt] = {
                    "id": tgt,
                    "type": "topic",
                    "label": link["target_id"].replace("_", " "),
                    "created_at": None,
                    "connections": 0,
                }
            if link["source_type"] == "topic" and src not in node_map:
                node_map[src] = {
                    "id": src,
                    "type": "topic",
                    "label": link["source_id"].replace("_", " "),
                    "created_at": None,
                    "connections": 0,
                }
            if src in node_map:
                node_map[src]["connections"] += 1
            if tgt in node_map:
                node_map[tgt]["connections"] += 1
            if src in node_map or tgt in node_map:
                edges.append(
                    {
                        "source": src,
                        "target": tgt,
                        "type": link["link_type"],
                        "weight": link["weight"],
                    }
                )

        max_conn = max((n["connections"] for n in node_map.values()), default=1) or 1
        for node in node_map.values():
            node["size"] = max(1, round(1 + 9 * node["connections"] / max_conn))

        return {"nodes": list(node_map.values()), "edges": edges}

    @app.get("/api/graph/node/{node_type}/{node_id}")
    async def get_graph_node(node_type: str, node_id: str, _=Depends(auth_dep)):
        links = await get_node_links(node_type, node_id)

        db = await get_connection()
        try:
            if node_type == "session":
                cursor = await db.execute(
                    "SELECT id, name, created_at, last_active, message_count FROM sessions WHERE id=?",
                    (node_id,),
                )
                row = await cursor.fetchone()
                node = (
                    {
                        "id": row[0],
                        "name": row[1],
                        "created_at": row[2],
                        "last_active": row[3],
                        "message_count": row[4],
                    }
                    if row
                    else None
                )
            elif node_type == "note":
                try:
                    note_pk = int(node_id)
                except ValueError:
                    raise HTTPException(status_code=404, detail="Node not found")
                cursor = await db.execute(
                    "SELECT id, title, content, created_at FROM notes WHERE id=?",
                    (note_pk,),
                )
                row = await cursor.fetchone()
                node = (
                    {
                        "id": row[0],
                        "title": row[1],
                        "content": row[2],
                        "created_at": row[3],
                    }
                    if row
                    else None
                )
            elif node_type == "topic":
                node = {"id": node_id, "label": node_id.replace("_", " ")}
            else:
                node = None
        finally:
            await db.close()

        if node is None:
            raise HTTPException(status_code=404, detail="Node not found")

        return {"node": node, "links": links}

    # ── Project knowledge refresh ────────────────────────────────────────────

    @app.post("/api/nexus-md/refresh", dependencies=[Depends(auth_dep)])
    async def refresh_nexus_md():
        ctx = orchestrator.context
        ok = ctx.reload_project_knowledge()
        if ok:
            return {"status": "ok", "length": len(ctx._nexus_md)}
        return {
            "status": "error",
            "message": "CLAUDE.md/NEXUS.md not found or project root not set",
        }

    # ── Workspace API ──────────────────────────────────────────────────────────

    @app.get("/api/workspace", dependencies=[Depends(auth_dep)])
    async def get_workspace():
        ctx = orchestrator.context
        wp_root = getattr(ctx, "_working_project_root", "")
        wp_md = getattr(ctx, "_working_project_md", "")
        if wp_root:
            return {
                "path": os.path.normpath(wp_root),
                "name": os.path.basename(os.path.normpath(wp_root)),
                "has_docs": bool(wp_md),
            }
        return None

    @app.post("/api/workspace", dependencies=[Depends(auth_dep)])
    async def set_workspace(body: dict):
        path = (body.get("path") or "").strip()
        if not path:
            raise HTTPException(status_code=400, detail="'path' required")
        if not os.path.isdir(path):
            raise HTTPException(status_code=400, detail="Directory not found")
        ctx = orchestrator.context
        ok = ctx.load_working_project(path)
        if ok:
            return {
                "path": os.path.normpath(path),
                "name": os.path.basename(os.path.normpath(path)),
                "has_docs": True,
            }
        return {
            "path": os.path.normpath(path),
            "name": os.path.basename(os.path.normpath(path)),
            "has_docs": False,
        }

    @app.delete("/api/workspace", dependencies=[Depends(auth_dep)])
    async def clear_workspace():
        ctx = orchestrator.context
        ctx._working_project_md = ""
        ctx._working_project_root = ""
        return {"status": "ok"}

    @app.post("/api/workspace/browse", dependencies=[Depends(auth_dep)])
    async def browse_workspace():
        """Open native folder picker dialog and return selected path."""
        import asyncio

        def _pick_folder() -> str:
            import tkinter as tk
            from tkinter import filedialog

            root = tk.Tk()
            root.withdraw()
            root.attributes("-topmost", True)
            path = filedialog.askdirectory(title="Выбери папку проекта")
            root.destroy()
            return path or ""

        path = await asyncio.to_thread(_pick_folder)
        if not path:
            return {"path": ""}
        return {"path": os.path.normpath(path)}

    # ── Hooks API ─────────────────────────────────────────────────────────────

    @app.get("/api/hooks", dependencies=[Depends(auth_dep)])
    async def get_hooks():
        hm = app.state.hook_manager
        if not hm:
            return {"hooks": []}
        return {"hooks": hm.get_hooks_info()}

    @app.post("/api/hooks/{name}/toggle", dependencies=[Depends(auth_dep)])
    async def toggle_hook(name: str, body: dict = None):
        hm = app.state.hook_manager
        if not hm:
            raise HTTPException(status_code=404, detail="Hook manager not available")
        enabled = (body or {}).get("enabled")
        if enabled is None:
            raise HTTPException(status_code=400, detail="'enabled' field required")
        ok = hm.set_enabled(name, enabled)
        if not ok:
            raise HTTPException(status_code=404, detail=f"Hook '{name}' not found")
        return {"name": name, "enabled": enabled}

    # ── Pipelines API ─────────────────────────────────────────────────────────

    @app.get("/api/pipelines", dependencies=[Depends(auth_dep)])
    async def get_pipelines():
        pe = app.state.pipeline_engine
        if not pe:
            return {"pipelines": []}
        return {"pipelines": pe.list_pipelines()}

    # ── Gamification API ───────────────────────────────────────────────────────

    @app.get("/api/gamification/projects", dependencies=[Depends(auth_dep)])
    async def gam_projects():
        ge = app.state.gamification_engine
        if not ge:
            return []
        return await ge.get_projects()

    @app.post("/api/gamification/projects", dependencies=[Depends(auth_dep)])
    async def gam_register_project(body: dict):
        ge = app.state.gamification_engine
        if not ge:
            raise HTTPException(status_code=503, detail="Gamification not available")
        return await ge.register_project(body["name"], body["git_path"])

    @app.get("/api/gamification/profile", dependencies=[Depends(auth_dep)])
    async def gam_profile(project: str = Query("nexus")):
        ge = app.state.gamification_engine
        if not ge:
            raise HTTPException(status_code=503, detail="Gamification not available")
        try:
            return await ge.get_profile(project)
        except ValueError:
            raise HTTPException(status_code=404, detail="Project not found")

    @app.get("/api/gamification/achievements", dependencies=[Depends(auth_dep)])
    async def gam_achievements(project: str = Query("nexus")):
        ge = app.state.gamification_engine
        if not ge:
            raise HTTPException(status_code=503, detail="Gamification not available")
        try:
            return await ge.get_achievements(project)
        except ValueError:
            raise HTTPException(status_code=404, detail="Project not found")

    @app.get("/api/gamification/activity", dependencies=[Depends(auth_dep)])
    async def gam_activity(project: str = Query("nexus"), days: int = Query(30)):
        ge = app.state.gamification_engine
        if not ge:
            raise HTTPException(status_code=503, detail="Gamification not available")
        try:
            return await ge.get_activity(project, days)
        except ValueError:
            raise HTTPException(status_code=404, detail="Project not found")

    @app.post("/api/gamification/scan", dependencies=[Depends(auth_dep)])
    async def gam_scan(project: str = Query("nexus")):
        ge = app.state.gamification_engine
        if not ge:
            raise HTTPException(status_code=503, detail="Gamification not available")
        try:
            result = await ge.scan(project)
        except ValueError:
            raise HTTPException(status_code=404, detail="Project not found")
        if result.get("level_up") and app.state.notifier:
            profile = await ge.get_profile(project)
            await app.state.notifier.notify(
                f"🎮 Level Up! Ты теперь {profile['level_name']} (Lv.{profile['level']})"
            )
        if result.get("new_achievements") and app.state.notifier:
            for ach in result["new_achievements"]:
                await app.state.notifier.notify(
                    f"🏆 Achievement Unlocked: {ach['icon']} {ach['name']}"
                )
        return result

    # ── Logs API ──────────────────────────────────────────────────────────────

    from cli.logging_config import LOGS_DIR

    def _read_log_file(path: str, max_lines: int = 2000) -> list[dict]:
        entries = []
        try:
            with open(path, encoding="utf-8") as f:
                lines = f.readlines()
            for line in lines[-max_lines:]:
                line = line.strip()
                if not line:
                    continue
                try:
                    entries.append(json.loads(line))
                except json.JSONDecodeError:
                    entries.append({"ts": "", "level": "RAW", "name": "", "msg": line})
        except FileNotFoundError:
            pass
        return entries

    @app.get("/api/logs/dates", dependencies=[Depends(auth_dep)])
    async def logs_dates():
        """List available log dates (YYYY-MM-DD sorted desc)."""
        os.makedirs(LOGS_DIR, exist_ok=True)
        dates = set()
        for fname in os.listdir(LOGS_DIR):
            if fname.endswith(".log"):
                # Extract date part (YYYY-MM-DD)
                date_part = fname.replace("-errors.log", "").replace(".log", "")
                if len(date_part) == 10:
                    dates.add(date_part)
        return {"dates": sorted(dates, reverse=True)}

    @app.get("/api/logs/{date}", dependencies=[Depends(auth_dep)])
    async def logs_get_date(
        date: str, level: str = Query("all"), search: str = Query("")
    ):
        """Get log entries for a specific date, optionally filtered."""
        if not date or len(date) != 10:
            raise HTTPException(
                status_code=400, detail="Invalid date format (expected YYYY-MM-DD)"
            )
        path = os.path.join(LOGS_DIR, f"{date}.log")
        entries = _read_log_file(path)
        if level != "all":
            entries = [
                e for e in entries if e.get("level", "").upper() == level.upper()
            ]
        if search:
            sl = search.lower()
            entries = [
                e
                for e in entries
                if sl in e.get("msg", "").lower() or sl in e.get("name", "").lower()
            ]
        return {"date": date, "entries": entries, "total": len(entries)}

    @app.get("/api/logs/recent/errors", dependencies=[Depends(auth_dep)])
    async def logs_recent_errors(n: int = Query(50)):
        """Get last N error entries from today's error log."""
        today = datetime.now().strftime("%Y-%m-%d")
        path = os.path.join(LOGS_DIR, f"{today}-errors.log")
        entries = _read_log_file(path)
        return {"entries": entries[-n:], "total": len(entries)}

    @app.post("/api/logs/analyze", dependencies=[Depends(auth_dep)])
    async def logs_analyze(n: int = Query(30)):
        """LLM analysis of recent error logs. Returns title, severity, explanation, suggestion."""
        today = datetime.now().strftime("%Y-%m-%d")
        error_path = os.path.join(LOGS_DIR, f"{today}-errors.log")
        all_path = os.path.join(LOGS_DIR, f"{today}.log")

        # Collect recent errors
        errors = _read_log_file(error_path)[-n:]
        if not errors:
            # Fall back to recent entries with WARNING+
            all_entries = _read_log_file(all_path)
            errors = [
                e
                for e in all_entries
                if e.get("level") in ("ERROR", "CRITICAL", "WARNING")
            ][-n:]

        if not errors:
            return {
                "title": "Нет ошибок",
                "severity": "ok",
                "explanation": "В логах за сегодня нет ошибок.",
                "suggestion": "",
            }

        log_text = "\n".join(
            f"[{e.get('ts', '')}] {e.get('level', '')} {e.get('name', '')}: {e.get('msg', '')}"
            + (f"\n{e['exc'][:300]}" if e.get("exc") else "")
            for e in errors
        )

        prompt = f"""Analyze these application error logs. Respond in Russian. Return JSON only:
{{"title": "short error title (max 60 chars)", "severity": "error|warning|info", "explanation": "clear explanation of what went wrong (2-3 sentences)", "suggestion": "concrete fix suggestion (1-2 sentences)"}}

Logs:
{log_text[:3000]}"""

        orchestrator = app.state.orchestrator
        if not orchestrator:
            raise HTTPException(status_code=503, detail="Orchestrator not available")

        route = orchestrator.router.select_provider(
            TaskType.CHAT, prefer_light=True, max_tier=3
        )
        if not route:
            raise HTTPException(status_code=503, detail="No LLM provider available")

        provider, model = route
        try:
            from providers.base import Message as LLMMessage

            completion = await provider.complete(
                messages=[
                    LLMMessage(
                        role="system",
                        content="You are a log analyzer. Return only valid JSON.",
                    ),
                    LLMMessage(role="user", content=prompt),
                ],
                model=model,
            )
            content = completion.content.strip()
            import re as _re

            md = _re.search(r"```(?:json)?\s*([\s\S]*?)```", content)
            if md:
                content = md.group(1).strip()
            result = json.loads(content)
            if not isinstance(result, dict):
                raise ValueError("Not a dict")
            return result
        except Exception as e:
            return {
                "title": "Ошибки в логах",
                "severity": "error",
                "explanation": f"Найдено {len(errors)} записей об ошибках. Анализ LLM недоступен: {e}",
                "suggestion": "Проверь логи вручную.",
            }

    @app.post("/api/logs/fix", dependencies=[Depends(auth_dep)])
    async def logs_fix(body: dict):
        """Generate a fix suggestion for the given error analysis."""
        error_title = body.get("title", "")
        explanation = body.get("explanation", "")
        suggestion = body.get("suggestion", "")
        today = datetime.now().strftime("%Y-%m-%d")
        error_path = os.path.join(LOGS_DIR, f"{today}-errors.log")
        errors = _read_log_file(error_path)[-20:]

        log_snippet = "\n".join(
            f"[{e.get('ts', '')}] {e.get('level', '')} {e.get('name', '')}: {e.get('msg', '')}"
            + (f"\n  → {e['exc'][:400]}" if e.get("exc") else "")
            for e in errors
        )

        prompt = f"""You are a Python developer. Analyze this error and provide a concrete fix.
Respond in Russian. Be specific about what file and what code to change.

Error: {error_title}
Analysis: {explanation}
Initial suggestion: {suggestion}

Recent error logs:
{log_snippet[:2000]}

Provide a detailed fix with:
1. Root cause
2. Exact file/function to fix
3. Code change (before/after if applicable)"""

        orchestrator = app.state.orchestrator
        if not orchestrator:
            raise HTTPException(status_code=503, detail="Orchestrator not available")
        route = orchestrator.router.select_provider(
            TaskType.REASONING, prefer_light=False, max_tier=2
        )
        if not route:
            raise HTTPException(status_code=503, detail="No LLM provider available")
        provider, model = route
        try:
            from providers.base import Message as LLMMessage

            completion = await provider.complete(
                messages=[LLMMessage(role="user", content=prompt)],
                model=model,
            )
            return {"fix": completion.content}
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    @app.post("/api/logs/report", dependencies=[Depends(auth_dep)])
    async def logs_report(date: str = Query(None)):
        """Generate a formatted error report for the given date."""
        if not date:
            date = datetime.now().strftime("%Y-%m-%d")
        error_path = os.path.join(LOGS_DIR, f"{date}-errors.log")
        all_path = os.path.join(LOGS_DIR, f"{date}.log")
        errors = _read_log_file(error_path)
        all_entries = _read_log_file(all_path)

        lines = [
            f"# NEXUS Error Report — {date}",
            f"Generated: {datetime.now().isoformat(timespec='seconds')}",
            "",
            f"## Summary",
            f"- Total log entries: {len(all_entries)}",
            f"- Errors/Critical: {len([e for e in all_entries if e.get('level') in ('ERROR', 'CRITICAL')])}",
            f"- Warnings: {len([e for e in all_entries if e.get('level') == 'WARNING'])}",
            "",
            "## Errors",
        ]
        for e in errors:
            lines.append(
                f"\n### [{e.get('ts', '')}] {e.get('level', '')} — {e.get('name', '')}"
            )
            lines.append(f"{e.get('msg', '')}")
            if e.get("exc"):
                lines.append(f"\n```\n{e['exc'][:800]}\n```")

        if not errors:
            lines.append("_No errors found for this date._")

        return {"report": "\n".join(lines), "date": date, "error_count": len(errors)}

    # ── Static files (must be last) ───────────────────────────────────────────

    if os.path.isdir(WEB_DIR):
        app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="static")

    return app


async def start_web_server(app, host: str = "0.0.0.0", port: int = 8765):
    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    await server.serve()
