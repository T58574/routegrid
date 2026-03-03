import json
import logging
import os
import re
from datetime import datetime

from fastapi import Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from starlette.requests import Request

from core.architecture_audit import ARCH_MODULE_DIRS, build_architecture_audit
from memory.db import get_connection
from providers.base import Message, TaskType

logger = logging.getLogger(__name__)


def register_architecture_routes(
    app,
    auth_dep,
    get_scheduler_runtime_metrics,
    get_scheduler_status,
):
    _arch_cache: dict = {"ts": 0.0, "data": None}
    _arch_module_dirs = ARCH_MODULE_DIRS

    @app.get("/api/architecture")
    async def get_architecture(refresh: bool = Query(False), _=Depends(auth_dep)):
        import time

        now = time.time()
        if not refresh and _arch_cache["data"] and now - _arch_cache["ts"] < 60:
            return _arch_cache["data"]

        root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
        audit = build_architecture_audit(root, ARCH_MODULE_DIRS)
        module_metrics = audit.get("modules", {})

        def m(module_id: str) -> dict:
            return module_metrics.get(module_id, {})

        nodes = [
            {
                "id": "core",
                "label": "Core",
                "group": "engine",
                "metrics": {**m("core")},
                "status": m("core").get("status", "healthy"),
                "description": "ReAct orchestrator loop, multi-step planner, parallel sub-agents, context management, LLM router",
                "icon": "\u2699",
                "x_hint": 0.5,
                "y_hint": 0.3,
            },
            {
                "id": "providers",
                "label": "Providers",
                "group": "engine",
                "metrics": {**m("providers")},
                "status": m("providers").get("status", "healthy"),
                "description": "Multi-provider LLM abstraction: Anthropic, Gemini, OpenAI-compatible (Groq, Cerebras, OpenRouter). Config-driven routing and failover.",
                "icon": "\U0001F916",
                "x_hint": 0.7,
                "y_hint": 0.2,
            },
            {
                "id": "tools",
                "label": "Tools",
                "group": "capabilities",
                "metrics": {**m("tools")},
                "status": m("tools").get("status", "healthy"),
                "description": "50+ LLM-callable async tools: PC control, file management, shell, notes, reminders, window management. Group-based filtering.",
                "icon": "\U0001F6E0",
                "x_hint": 0.3,
                "y_hint": 0.5,
            },
            {
                "id": "audio",
                "label": "Audio (removed)",
                "group": "capabilities",
                "metrics": {**m("audio")},
                "status": "healthy",
                "description": "TTS/STT path removed from Web UI and API to reduce code surface and context overhead.",
                "icon": "\U0001F399",
                "x_hint": 0.2,
                "y_hint": 0.3,
            },
            {
                "id": "memory",
                "label": "Memory",
                "group": "data",
                "metrics": {**m("memory")},
                "status": m("memory").get("status", "healthy"),
                "description": "SQLite + FTS5 memory store. Non-destructive summarization, TTL/LFU eviction, fact store, observability metrics.",
                "icon": "\U0001F9E0",
                "x_hint": 0.5,
                "y_hint": 0.7,
            },
            {
                "id": "interfaces",
                "label": "Interfaces",
                "group": "interface",
                "metrics": {**m("interfaces")},
                "status": m("interfaces").get("status", "healthy"),
                "description": "FastAPI web server (REST + WebSocket streaming), Telegram alert bot, WebSocket notification broadcaster.",
                "icon": "\U0001F310",
                "x_hint": 0.8,
                "y_hint": 0.5,
            },
            {
                "id": "symbiont",
                "label": "Symbiont",
                "group": "intelligence",
                "metrics": {**m("symbiont")},
                "status": m("symbiont").get("status", "healthy"),
                "description": "Background intelligence: 3 monitors (system/crypto/news), habit tracker, LLM morning briefing, 9 content feed sources.",
                "icon": "\U0001F52E",
                "x_hint": 0.2,
                "y_hint": 0.7,
            },
            {
                "id": "scheduler",
                "label": "Scheduler",
                "group": "intelligence",
                "metrics": {**m("scheduler"), **get_scheduler_runtime_metrics()},
                "status": m("scheduler").get("status", get_scheduler_status()),
                "description": "APScheduler-driven jobs: feed polling, reminder delivery, mood check, morning briefing trigger.",
                "icon": "\u23F0",
                "x_hint": 0.1,
                "y_hint": 0.5,
            },
            {
                "id": "mcp_client",
                "label": "MCP Client",
                "group": "capabilities",
                "metrics": {**m("mcp_client")},
                "status": m("mcp_client").get("status", "healthy"),
                "description": "Model Context Protocol client - connects to external MCP servers, auto-discovers and registers their tools as toggleable groups.",
                "icon": "\U0001F50C",
                "x_hint": 0.15,
                "y_hint": 0.15,
            },
            {
                "id": "web",
                "label": "Web UI",
                "group": "interface",
                "metrics": {**m("web")},
                "status": m("web").get("status", "healthy"),
                "description": "Vanilla JS SPA - dark glassmorphism theme. IIFE modules: NexusChat, NexusDashboard, NexusAPI, NexusApp. Markdown via marked.js + DOMPurify.",
                "icon": "\U0001F5A5",
                "x_hint": 0.95,
                "y_hint": 0.3,
            },
            {
                "id": "cli",
                "label": "CLI",
                "group": "interface",
                "metrics": {**m("cli")},
                "status": m("cli").get("status", "healthy"),
                "description": "Rich-based TUI (Textual), startup display, setup commands for API keys and configuration.",
                "icon": "\U0001F4BB",
                "x_hint": 0.95,
                "y_hint": 0.7,
            },
            {
                "id": "data",
                "label": "Config & Data",
                "group": "data",
                "metrics": {**m("data")},
                "status": m("data").get("status", "healthy"),
                "description": "models.yaml (all LLM routing config), mcp_servers.yaml, apps.json, nexus.db (SQLite). Single source of truth for provider/model config.",
                "icon": "\U0001F4CA",
                "x_hint": 0.5,
                "y_hint": 0.9,
            },
            {
                "id": "utils",
                "label": "Utils",
                "group": "engine",
                "metrics": {**m("utils")},
                "status": m("utils").get("status", "healthy"),
                "description": "Shared utilities: output formatting, RU->EN translator (Google Translate) to reduce LLM tokenization cost on Cyrillic input.",
                "icon": "\U0001F9F0",
                "x_hint": 0.65,
                "y_hint": 0.5,
            },
        ]

        edges = audit.get("edges", [])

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

        grouped: dict[str, list] = {}
        for item in db_items:
            mid = item["module_id"]
            if mid not in grouped:
                grouped[mid] = []
            grouped[mid].append(item)

        improvements = [{"module": mid, "items": items} for mid, items in grouped.items()]

        result = {
            "nodes": nodes,
            "edges": edges,
            "improvements": improvements,
            "audit": audit,
        }
        _arch_cache["ts"] = now
        _arch_cache["data"] = result
        return result

    @app.get("/api/architecture/audit")
    async def get_architecture_audit(refresh: bool = Query(False), _=Depends(auth_dep)):
        if not refresh and _arch_cache["data"] and _arch_cache["data"].get("audit"):
            return _arch_cache["data"]["audit"]
        root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
        return build_architecture_audit(root, ARCH_MODULE_DIRS)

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

    @app.post("/api/architecture/research/{module_id}")
    async def research_module(module_id: str, _=Depends(auth_dep)):
        if module_id not in _arch_module_dirs:
            raise HTTPException(status_code=404, detail="Unknown module")

        router = app.state.orchestrator.router
        result = router.select_provider(TaskType.CHAT, prefer_light=False)
        if not result:
            return JSONResponse({"error": "No provider available"}, status_code=503)

        provider, model = result
        arch_root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
        subdir, exts = _arch_module_dirs[module_id]
        module_path = os.path.join(arch_root, subdir)

        source_parts = []
        total_chars = 0
        max_chars = 15000
        if os.path.isdir(module_path):
            for dirpath, _, filenames in os.walk(module_path):
                for fname in filenames:
                    if any(fname.endswith(ext) for ext in exts) and total_chars < max_chars:
                        fpath = os.path.join(dirpath, fname)
                        rel = os.path.relpath(fpath, arch_root)
                        try:
                            with open(fpath, encoding="utf-8", errors="ignore") as f:
                                content = f.read(max_chars - total_chars)
                            source_parts.append(f"### {rel}\n{content}")
                            total_chars += len(content)
                        except OSError:
                            pass

        source_code = "\n\n".join(source_parts) if source_parts else "(no source files found)"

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
            match = re.search(r"```(?:json)?\s*(\[[\s\S]*?\])\s*```", raw)
            if match:
                raw = match.group(1)
            else:
                arr_match = re.search(r"\[[\s\S]*\]", raw)
                if arr_match:
                    raw = arr_match.group(0)
            items = json.loads(raw)
        except Exception as e:
            logger.error("Research LLM error for %s: %s", module_id, e)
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

        _arch_cache["ts"] = 0
        return {"ok": True, "improvements": saved}
