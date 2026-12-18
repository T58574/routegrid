"""FastAPI + WebSocket server вЂ” routes, streaming, bridge dispatch."""

import asyncio
import json
import logging
import re
import os
import subprocess
import time
import uuid
import httpx
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from fastapi import (
    FastAPI,
    WebSocket,
    WebSocketDisconnect,
    HTTPException,
    Depends,
    Query,
)
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
from starlette.requests import Request
import uvicorn
from gamification.session_achievements import SessionAchievementsService
from memory.db import get_connection
from memory.graph_builder import build_session_links
from memory.orchestrator_sessions import OrchestratorSessionStore
from interfaces.api.budget import register_budget_routes
from interfaces.api.chat_rest import register_chat_rest_routes
from interfaces.api.copilot import register_copilot_routes
from interfaces.api.content_memory import register_content_memory_routes
from interfaces.api.model_admin import register_model_admin_routes
from interfaces.api.status_models import register_status_model_routes
from interfaces.api.macros import register_macro_routes
from interfaces.api.logs import register_log_routes


from interfaces.api.graph import register_graph_routes
from interfaces.api.system import register_system_routes
from core.claude_bridge import ClaudeBridge
from core.cli_tool_proxy import CliToolProxy
from core.codex_bridge import CodexBridge
from core.copilot_bridge import CopilotBridge
from core.cursor_bridge import CursorBridge
from core.github_cli_bridge import GitHubCliBridge
from core.multi_orchestrator import MultiOrchestrator
from core.smart_router import SmartRouter, Backend
from utils.async_utils import safe_bg
from tools.notes import create_note, toggle_note, update_note, archive_note, delete_note
from tools.reminders import create_reminder, delete_reminder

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
_rugad_engine = None
_fact_store = None
_CLAUDE_DEFAULT_TOOLS = list(ClaudeBridge.DEFAULT_TOOLS)

_CLAUDE_DEFAULT_SETTINGS = {
    "model": "",
    "system_prompt": "",
    "allowed_tools": _CLAUDE_DEFAULT_TOOLS,
}

_CODEX_DEFAULT_SETTINGS = {
    "model": "",
    "sandbox": "workspace-write",
    "approval": "never",
    "working_dir": "",
}

_CURSOR_DEFAULT_SETTINGS = {
    "model": "",
    "cmd": "agent",
    "print_mode": True,
    "working_dir": "",
}

_COPILOT_DEFAULT_SETTINGS = {
    "model": "",
    "system_prompt": "",
    "autopilot": True,
    "allow_all": True,
    "silent": True,
}

_GITHUB_DEFAULT_SETTINGS = {
    "working_dir": "",
}

_DIRECT_MODE_BACKENDS = {
    "claude": Backend.CLAUDE_CLI,
    "codex": Backend.CODEX_CLI,
    "copilot": Backend.COPILOT_CLI,
    "cursor": Backend.CURSOR_CLI,
}

_CLI_BACKEND_TO_BRIDGE_TYPE = {
    Backend.CLAUDE_CLI: "claude",
    Backend.CODEX_CLI: "codex",
    Backend.COPILOT_CLI: "copilot",
    Backend.CURSOR_CLI: "cursor",
}

_CHAT_MODEL_SELECTION_DEFAULT = {
    "provider": "",
    "model": "",
}


@dataclass
class ChatExecutionConfig:
    mode: str
    request_id: str
    selected_provider: str = ""
    selected_model: str = ""
    manual_model_forced: bool = False
    force_light: bool | None = None


@dataclass
class ChatExecutionDecision:
    backend: Backend
    route_category: str
    route_confidence: float
    route_reasoning: str
    router_decision: dict[str, Any] | None = None


def set_soul_refs(core_memory, soul_engine, fact_store, rugad_engine=None):
    global _core_memory, _soul_engine, _fact_store, _rugad_engine
    _core_memory = core_memory
    _soul_engine = soul_engine
    _fact_store = fact_store
    _rugad_engine = rugad_engine


async def _load_monitor_json_config(monitor_type: str, defaults: dict) -> dict:
    db = await get_connection()
    try:
        cursor = await db.execute(
            "SELECT config FROM monitor_configs WHERE monitor_type = ?",
            (monitor_type,),
        )
        row = await cursor.fetchone()
    finally:
        await db.close()

    if not row or not row[0]:
        return dict(defaults)

    try:
        raw = json.loads(row[0])
        if not isinstance(raw, dict):
            return dict(defaults)
    except Exception:
        return dict(defaults)

    merged = dict(defaults)
    merged.update(raw)
    return merged


async def _save_monitor_json_config(monitor_type: str, payload: dict) -> None:
    db = await get_connection()
    try:
        await db.execute(
            "INSERT INTO monitor_configs (monitor_type, enabled, config) VALUES (?, 1, ?) "
            "ON CONFLICT(monitor_type) DO UPDATE SET config = excluded.config",
            (monitor_type, json.dumps(payload)),
        )
        await db.commit()
    finally:
        await db.close()


async def _load_claude_settings() -> dict:
    data = await _load_monitor_json_config(
        "__claude_settings", _CLAUDE_DEFAULT_SETTINGS
    )
    tools = data.get("allowed_tools")
    if not isinstance(tools, list):
        tools = list(_CLAUDE_DEFAULT_TOOLS)
    data["allowed_tools"] = [t for t in tools if t in _CLAUDE_DEFAULT_TOOLS]
    if not data["allowed_tools"]:
        data["allowed_tools"] = list(_CLAUDE_DEFAULT_TOOLS)
    data["model"] = str(data.get("model", "") or "")
    data["system_prompt"] = str(data.get("system_prompt", "") or "")
    return data


async def _load_codex_settings() -> dict:
    data = await _load_monitor_json_config("__codex_settings", _CODEX_DEFAULT_SETTINGS)
    sandbox = str(data.get("sandbox", "workspace-write") or "workspace-write")
    approval = str(data.get("approval", "never") or "never")
    if sandbox not in ("read-only", "workspace-write", "danger-full-access"):
        sandbox = "workspace-write"
    if approval not in ("untrusted", "on-request", "never"):
        approval = "never"
    return {
        "model": str(data.get("model", "") or ""),
        "sandbox": sandbox,
        "approval": approval,
        "working_dir": str(data.get("working_dir", "") or ""),
    }


async def _load_cursor_settings() -> dict:
    data = await _load_monitor_json_config(
        "__cursor_settings", _CURSOR_DEFAULT_SETTINGS
    )
    cmd = str(data.get("cmd", "") or "agent").strip() or "agent"
    print_mode_raw = data.get("print_mode", True)
    if isinstance(print_mode_raw, bool):
        print_mode = print_mode_raw
    else:
        print_mode = str(print_mode_raw).strip().lower() in {"1", "true", "yes", "on"}
    return {
        "model": str(data.get("model", "") or ""),
        "cmd": cmd,
        "print_mode": bool(print_mode),
        "working_dir": str(data.get("working_dir", "") or ""),
    }


async def _load_copilot_settings() -> dict:
    data = await _load_monitor_json_config(
        "__copilot_settings", _COPILOT_DEFAULT_SETTINGS
    )
    return {
        "model": str(data.get("model", "") or ""),
        "system_prompt": str(data.get("system_prompt", "") or ""),
        "autopilot": bool(data.get("autopilot", True)),
        "allow_all": bool(data.get("allow_all", True)),
        "silent": bool(data.get("silent", True)),
    }


async def _load_github_settings() -> dict:
    data = await _load_monitor_json_config(
        "__github_settings", _GITHUB_DEFAULT_SETTINGS
    )
    return {
        "working_dir": str(data.get("working_dir", "") or ""),
    }


def _unique_tool_names(tools: list[str] | None) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for raw_name in tools or []:
        name = str(raw_name or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        result.append(name)
    return result


def _provider_has_model(provider, model_name: str) -> bool:
    target = str(model_name or "").strip()
    if not target:
        return False
    for attr in ("MODEL_CHAINS", "MODEL_CHAINS_LIGHT"):
        chains = getattr(provider, attr, None) or {}
        for chain in chains.values():
            if target in (chain or []):
                return True
    return False


def _extract_manual_model_selection(raw_selection, router) -> tuple[str, str]:
    if not isinstance(raw_selection, dict):
        return "", ""
    provider_name = str(raw_selection.get("provider", "") or "").strip()
    model_name = str(raw_selection.get("model", "") or "").strip()
    if not provider_name or not model_name:
        return "", ""
    provider = router.providers.get(provider_name)
    if not provider or not provider.is_available():
        return "", ""
    if not _provider_has_model(provider, model_name):
        return "", ""
    return provider_name, model_name


def _normalize_chat_model_selection(raw_selection, router) -> dict[str, str]:
    provider, model = _extract_manual_model_selection(raw_selection, router)
    return {
        "provider": provider,
        "model": model,
    }


def _build_chat_execution_config(
    *,
    mode: str,
    request_id: str,
    model_selection: dict[str, Any] | None = None,
) -> ChatExecutionConfig:
    normalized_mode = str(mode or "auto").strip() or "auto"
    provider = str((model_selection or {}).get("provider", "") or "").strip()
    model = str((model_selection or {}).get("model", "") or "").strip()
    return ChatExecutionConfig(
        mode=normalized_mode,
        request_id=str(request_id or "").strip(),
        selected_provider=provider,
        selected_model=model,
        manual_model_forced=bool(provider and model),
        force_light=(
            True if normalized_mode == "light" else (False if normalized_mode == "heavy" else None)
        ),
    )


def _chat_execution_config_payload(
    execution_config: ChatExecutionConfig,
) -> dict[str, Any]:
    return {
        "mode": execution_config.mode,
        "model_selection": {
            "provider": execution_config.selected_provider,
            "model": execution_config.selected_model,
        },
        "routing_flags": {
            "manual_model_forced": execution_config.manual_model_forced,
            "force_light": execution_config.force_light,
        },
    }


def _build_session_message_metadata_from_execution(
    execution_config: ChatExecutionConfig,
    *,
    backend: str,
    provider: str = "",
    model: str = "",
    total_tokens: int = 0,
    input_tokens: int = 0,
    output_tokens: int = 0,
    tools: list[str] | None = None,
    router_decision: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return _build_session_message_metadata(
        mode=execution_config.mode,
        backend=backend,
        provider=provider,
        model=model,
        total_tokens=total_tokens,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        tools=tools,
        request_id=execution_config.request_id,
        router_decision=router_decision,
        selected_provider=execution_config.selected_provider,
        selected_model=execution_config.selected_model,
    )


def _initial_backend_for_mode(mode: str) -> str:
    if mode == "auto":
        return ""
    backend = _DIRECT_MODE_BACKENDS.get(mode)
    if backend is not None:
        return backend.value
    return Backend.PROVIDER_API.value


async def _resolve_chat_execution_decision(
    app: FastAPI,
    *,
    content: str,
    execution_config: ChatExecutionConfig,
) -> ChatExecutionDecision:
    mode = execution_config.mode
    if mode == "auto":
        if execution_config.manual_model_forced:
            category = "model_manual"
            confidence = 1.0
            reasoning = (
                "Manual model selected: "
                f"{execution_config.selected_provider}/{execution_config.selected_model}"
            )
            return ChatExecutionDecision(
                backend=Backend.PROVIDER_API,
                route_category=category,
                route_confidence=confidence,
                route_reasoning=reasoning,
                router_decision={
                    "backend": Backend.PROVIDER_API.value,
                    "category": category,
                    "confidence": confidence,
                    "reasoning": reasoning,
                    "used_llm": False,
                    "fallback_chain": [],
                },
            )
        decision = await app.state.smart_router.route(content)
        return ChatExecutionDecision(
            backend=decision.backend,
            route_category=decision.category.value,
            route_confidence=round(float(decision.confidence), 2),
            route_reasoning=str(decision.reasoning or ""),
            router_decision=_router_decision_metadata(decision),
        )
    direct_backend = _DIRECT_MODE_BACKENDS.get(mode)
    if direct_backend is not None:
        return ChatExecutionDecision(
            backend=direct_backend,
            route_category=f"mode_{mode}",
            route_confidence=1.0,
            route_reasoning=f"Direct mode '{mode}'",
        )
    return ChatExecutionDecision(
        backend=Backend.PROVIDER_API,
        route_category=f"mode_{mode or 'provider_api'}",
        route_confidence=1.0,
        route_reasoning=f"Provider API mode '{mode or 'provider_api'}'",
    )


async def _ensure_user_mode_loaded(app: FastAPI) -> str:
    if not getattr(app.state, "_mode_loaded", False):
        try:
            db = await get_connection()
            try:
                cursor = await db.execute(
                    "SELECT config FROM monitor_configs WHERE monitor_type = '__user_mode'"
                )
                row = await cursor.fetchone()
                if row and row[0]:
                    app.state.user_mode = str(row[0]).strip() or "auto"
            finally:
                await db.close()
        except Exception:
            pass
        app.state._mode_loaded = True
    mode = str(getattr(app.state, "user_mode", "auto") or "auto").strip()
    if not mode:
        mode = "auto"
    app.state.user_mode = mode
    return mode


async def _load_chat_model_selection_for_state(app: FastAPI, router) -> dict[str, str]:
    raw_selection = await _load_monitor_json_config(
        "__chat_model_selection",
        _CHAT_MODEL_SELECTION_DEFAULT,
    )
    normalized = _normalize_chat_model_selection(raw_selection, router)
    app.state.chat_model_selection = normalized
    app.state._chat_model_selection_loaded = True
    return dict(normalized)


async def _ensure_chat_model_selection_loaded(
    app: FastAPI, router
) -> dict[str, str]:
    if not getattr(app.state, "_chat_model_selection_loaded", False):
        return await _load_chat_model_selection_for_state(app, router)
    current = getattr(app.state, "chat_model_selection", None)
    if isinstance(current, dict):
        normalized = _normalize_chat_model_selection(current, router)
        app.state.chat_model_selection = normalized
        return dict(normalized)
    return await _load_chat_model_selection_for_state(app, router)


def _bridge_backend_value(bridge_type: str) -> str:
    return {
        "claude": Backend.CLAUDE_CLI.value,
        "codex": Backend.CODEX_CLI.value,
        "copilot": Backend.COPILOT_CLI.value,
        "cursor": Backend.CURSOR_CLI.value,
    }.get(bridge_type, bridge_type)


def _router_decision_metadata(decision) -> dict[str, Any] | None:
    if decision is None:
        return None
    return {
        "backend": decision.backend.value,
        "category": decision.category.value,
        "confidence": round(float(decision.confidence), 2),
        "reasoning": str(decision.reasoning or ""),
        "used_llm": bool(getattr(decision, "used_llm", False)),
        "fallback_chain": [backend.value for backend in decision.fallback_chain],
    }


def _build_session_message_metadata(
    *,
    mode: str,
    backend: str,
    provider: str = "",
    model: str = "",
    total_tokens: int = 0,
    input_tokens: int = 0,
    output_tokens: int = 0,
    tools: list[str] | None = None,
    request_id: str = "",
    router_decision: dict[str, Any] | None = None,
    selected_provider: str = "",
    selected_model: str = "",
) -> dict[str, Any]:
    metadata = {
        "mode": str(mode or ""),
        "backend": str(backend or ""),
        "provider": str(provider or ""),
        "model": str(model or ""),
        "tokens": {
            "total": max(int(total_tokens or 0), 0),
            "input": max(int(input_tokens or 0), 0),
            "output": max(int(output_tokens or 0), 0),
        },
        "tools": _unique_tool_names(tools),
        "request_id": str(request_id or ""),
    }
    if router_decision:
        metadata["router_decision"] = router_decision
    if selected_provider or selected_model:
        metadata["selected_model"] = {
            "provider": str(selected_provider or ""),
            "model": str(selected_model or ""),
        }
    return metadata


# в”Ђв”Ђ Orchestrator decompose settings (persisted) в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

_ORCH_DECOMPOSE_DEFAULTS: dict = {
    "enabled": True,
    "max_agents": 4,
    "simple_threshold": 3,
    "prefer_light_models": True,
    "ask_questions": True,
    "max_rounds": 3,
    "decompose_provider": "auto",
}


async def _load_orchestrator_decompose_settings() -> dict:
    """Load persisted orchestrator decompose settings from DB."""
    return await _load_monitor_json_config(
        "__orchestrator_decompose", _ORCH_DECOMPOSE_DEFAULTS
    )


async def _save_orchestrator_decompose_settings(payload: dict) -> None:
    """Persist orchestrator decompose settings to DB."""
    await _save_monitor_json_config("__orchestrator_decompose", payload)


def _make_auth_dependency(auth_token: str):
    async def _check_auth(request: Request):
        if not auth_token:
            return
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer ") or header[7:] != auth_token:
            raise HTTPException(status_code=401, detail="Unauthorized")

    return _check_auth


def create_web_app(
    orchestrator,
    memory,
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
    app.state.app_db = app_db
    app.state.auth_token = auth_token
    app.state.user_mode = "auto"
    app.state.chat_model_selection = dict(_CHAT_MODEL_SELECTION_DEFAULT)
    app.state.notifier = notifier
    app.state.mcp_manager = mcp_manager
    app.state.session_manager = session_manager
    if session_manager and hasattr(session_manager, "get_achievements_service"):
        app.state.session_achievements = session_manager.get_achievements_service()
    else:
        app.state.session_achievements = SessionAchievementsService(get_connection)
    app.state.hook_manager = hook_manager
    app.state.pipeline_engine = pipeline_engine
    app.state.gamification_engine = gamification_engine
    app.state.last_health_check: dict | None = None
    app.state.claude_bridge: ClaudeBridge | None = None
    app.state.codex_bridge: CodexBridge | None = None
    app.state.copilot_bridge: CopilotBridge | None = None
    app.state.cursor_bridge: CursorBridge | None = None
    # SmartRouter for Auto mode backend selection
    _sr_bridges: dict = {}
    app.state._sr_bridges = _sr_bridges
    from config import settings as _cfg

    _sr = SmartRouter(
        router=orchestrator.router,
        llm_gateway=orchestrator.llm_gateway,
        bridges=_sr_bridges,
        confidence_threshold=_cfg.smart_router_confidence_threshold,
        llm_enabled=_cfg.smart_router_llm_enabled,
    )
    _sr.update_settings(cli_priority_str=_cfg.smart_router_cli_priority)
    app.state.smart_router = _sr
    del _cfg, _sr
    roles_path = os.path.join(
        os.path.dirname(os.path.dirname(__file__)), "data", "orchestrator_roles.yaml"
    )
    app.state.multi_orchestrator = MultiOrchestrator(
        router=orchestrator.router,
        roles_path=roles_path,
        tool_registry=getattr(orchestrator, "tools", None),
        llm_gateway=orchestrator.llm_gateway,
    )
    app.state.cli_tool_proxy = CliToolProxy(getattr(orchestrator, "tools", None))
    app.state.orchestrator_store = OrchestratorSessionStore()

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

    # в”Ђв”Ђ SmartRouter helpers в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

    async def _get_or_create_bridge(backend: Backend):
        """Lazy-init and return the bridge for a given backend."""
        if backend == Backend.CLAUDE_CLI:
            bridge = app.state.claude_bridge
            if bridge is None:
                cs = await _load_claude_settings()
                bridge = ClaudeBridge(
                    system_prompt=cs["system_prompt"],
                    model=cs["model"],
                    allowed_tools=cs["allowed_tools"],
                )
                app.state.claude_bridge = bridge
                app.state._sr_bridges["claude"] = bridge
            return bridge
        elif backend == Backend.CODEX_CLI:
            bridge = app.state.codex_bridge
            if bridge is None:
                cds = await _load_codex_settings()
                bridge = CodexBridge(
                    model=cds["model"],
                    sandbox=cds["sandbox"],
                    approval=cds["approval"],
                    working_dir=cds["working_dir"],
                )
                app.state.codex_bridge = bridge
                app.state._sr_bridges["codex"] = bridge
            return bridge
        elif backend == Backend.COPILOT_CLI:
            bridge = app.state.copilot_bridge
            if bridge is None:
                cs = await _load_copilot_settings()
                bridge = CopilotBridge(
                    model=cs["model"],
                    system_prompt=cs["system_prompt"],
                    autopilot=cs["autopilot"],
                    allow_all=cs["allow_all"],
                    silent=cs["silent"],
                )
                app.state.copilot_bridge = bridge
                app.state._sr_bridges["copilot"] = bridge
            return bridge
        elif backend == Backend.CURSOR_CLI:
            bridge = app.state.cursor_bridge
            if bridge is None:
                cs = await _load_cursor_settings()
                bridge = CursorBridge(
                    model=cs["model"],
                    cmd=cs["cmd"],
                    print_mode=cs["print_mode"],
                    working_dir=cs["working_dir"],
                )
                app.state.cursor_bridge = bridge
                app.state._sr_bridges["cursor"] = bridge
            return bridge
        return None

    async def _stream_bridge(
        websocket,
        bridge,
        content,
        sm,
        session_id,
        bridge_type: str,
        *,
        execution_config: ChatExecutionConfig,
        user_message_id: int = 0,
        router_decision: dict[str, Any] | None = None,
    ):
        """Unified CLI bridge streaming - handles chunk/tool/done/error events.

        Streams chunks to WebSocket in real-time (not buffered).
        Supports CliToolProxy for NEXUS tool access from CLI backends.
        """
        full_parts: list[str] = []
        tool_type = "claude_tool" if bridge_type == "claude" else "tool"
        backend = _bridge_backend_value(bridge_type)
        proxy = app.state.cli_tool_proxy
        if proxy and bridge_type in {"claude", "codex", "cursor"}:
            last_done_event: dict[str, Any] = {}
            streamed_parts: list[str] = []  # All text sent to WebSocket

            async def _run_once(cli_prompt: str) -> tuple[str, list[str]]:
                chunks: list[str] = []
                tools: list[str] = []
                nonlocal last_done_event
                async for event in bridge.stream_response(cli_prompt):
                    etype = event.get("type")
                    if etype == "chunk":
                        data = str(event.get("data", ""))
                        chunks.append(data)
                        streamed_parts.append(data)
                        # Stream to WebSocket in real-time
                        await websocket.send_text(
                            json.dumps({"type": "chunk", "data": data})
                        )
                    elif etype == "tool":
                        tname = str(event.get("name", f"{bridge_type}_event"))
                        tools.append(tname)
                        await websocket.send_text(
                            json.dumps({"type": tool_type, "name": tname})
                        )
                    elif etype == "done":
                        last_done_event = dict(event)
                    elif etype == "error":
                        raise RuntimeError(
                            str(event.get("message", f"{bridge_type} CLI failed"))
                        )
                return "".join(chunks).strip(), tools

            async def _on_nexus_tool_start(name: str, _args: dict[str, Any]) -> None:
                await websocket.send_text(json.dumps({"type": tool_type, "name": name}))

            async def _on_nexus_tool_result(
                name: str, result: str, is_error: bool
            ) -> None:
                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "tool_result",
                            "name": name,
                            "result": result,
                            "is_error": bool(is_error),
                            "is_dangerous": False,
                            "full_length": len(result or ""),
                        }
                    )
                )

            try:
                final_text, all_tools = await proxy.run(
                    run_once=_run_once,
                    user_prompt=content,
                    on_tool_start=_on_nexus_tool_start,
                    on_tool_result=_on_nexus_tool_result,
                )
            except Exception as e:
                await websocket.send_text(
                    json.dumps({"type": "error", "message": str(e)})
                )
                return full_parts

            # Text was already streamed in real-time via _run_once.
            # Use streamed_parts for session memory (what the user actually saw).
            full_parts = list(streamed_parts)

            # If CLI produced no output, notify the user
            if not full_parts or not "".join(full_parts).strip():
                logger.warning(
                    "_stream_bridge[%s]: CLI returned empty response",
                    bridge_type,
                )
                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "error",
                            "message": f"{bridge_type.title()} CLI РЅРµ РІРµСЂРЅСѓР» РѕС‚РІРµС‚. РџСЂРѕРІРµСЂСЊС‚Рµ РїРѕРґРєР»СЋС‡РµРЅРёРµ ({bridge_type} --version).",
                        }
                    )
                )

            done_event = dict(last_done_event)
            if not done_event:
                provider_default = {
                    "claude": "claude-code",
                    "codex": "codex-cli",
                    "copilot": "copilot-cli",
                    "cursor": "cursor-cli",
                }.get(bridge_type, f"{bridge_type}-cli")
                model_default = {
                    "claude": "claude",
                    "codex": "codex-default",
                    "copilot": "copilot-default",
                    "cursor": "cursor-default",
                }.get(bridge_type, "default")
                done_event = {
                    "type": "done",
                    "provider": provider_default,
                    "model": model_default,
                    "total_tokens": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "context_pct": 0,
                }

            done_event["tools"] = _unique_tool_names(all_tools)
            done_event["session_id"] = session_id
            done_event["working_project"] = None
            done_event["backend"] = backend
            done_event["mode"] = execution_config.mode
            done_event["request_id"] = execution_config.request_id
            done_event["selected_provider"] = execution_config.selected_provider
            done_event["selected_model"] = execution_config.selected_model
            if router_decision:
                done_event["router_decision"] = router_decision
            message_metadata = _build_session_message_metadata_from_execution(
                execution_config,
                backend=backend,
                provider=str(done_event.get("provider", "") or ""),
                model=str(done_event.get("model", "") or ""),
                total_tokens=done_event.get("total_tokens", 0),
                input_tokens=done_event.get("input_tokens", 0),
                output_tokens=done_event.get("output_tokens", 0),
                tools=all_tools,
                router_decision=router_decision,
            )
            if sm and session_id:
                full_response = "".join(full_parts)
                await sm.update_message_metadata(user_message_id, message_metadata)
                await sm.add_message(
                    session_id,
                    "assistant",
                    full_response,
                    metadata=message_metadata,
                )
                session_info = await sm.get_session(session_id)
                is_first = session_info and session_info["message_count"] <= 2
                if is_first:
                    safe_bg(
                        _generate_session_name(
                            websocket,
                            sm,
                            session_id,
                            content,
                            orchestrator.router,
                            orchestrator.llm_gateway,
                        ),
                        "gen_session_name",
                    )
            await websocket.send_text(json.dumps(done_event))
            return full_parts

        _bridge_evt_n = 0
        all_tools: list[str] = []
        async for event in bridge.stream_response(content):
            _bridge_evt_n += 1
            etype = event.get("type")
            logger.debug(
                "_stream_bridge[%s] event #%d type=%s",
                bridge_type,
                _bridge_evt_n,
                etype,
            )
            if etype == "chunk":
                data = event.get("data", "")
                full_parts.append(data)
                await websocket.send_text(json.dumps({"type": "chunk", "data": data}))
            elif etype == "tool":
                tool_name = event.get("name", f"{bridge_type}_event")
                all_tools.append(str(tool_name))
                await websocket.send_text(
                    json.dumps(
                        {
                            "type": tool_type,
                            "name": tool_name,
                        }
                    )
                )
            elif etype == "done":
                event["tools"] = _unique_tool_names(all_tools)
                event["session_id"] = session_id
                event["working_project"] = None
                event["backend"] = backend
                event["mode"] = execution_config.mode
                event["request_id"] = execution_config.request_id
                event["selected_provider"] = execution_config.selected_provider
                event["selected_model"] = execution_config.selected_model
                if router_decision:
                    event["router_decision"] = router_decision
                message_metadata = _build_session_message_metadata_from_execution(
                    execution_config,
                    backend=backend,
                    provider=str(event.get("provider", "") or ""),
                    model=str(event.get("model", "") or ""),
                    total_tokens=event.get("total_tokens", 0),
                    input_tokens=event.get("input_tokens", 0),
                    output_tokens=event.get("output_tokens", 0),
                    tools=all_tools,
                    router_decision=router_decision,
                )
                if sm and session_id:
                    full_response = "".join(full_parts)
                    await sm.update_message_metadata(user_message_id, message_metadata)
                    await sm.add_message(
                        session_id,
                        "assistant",
                        full_response,
                        metadata=message_metadata,
                    )
                    session_info = await sm.get_session(session_id)
                    is_first = session_info and session_info["message_count"] <= 2
                    if is_first:
                        safe_bg(
                            _generate_session_name(
                                websocket,
                                sm,
                                session_id,
                                content,
                                orchestrator.router,
                                orchestrator.llm_gateway,
                            ),
                            "gen_session_name",
                        )
                event["session_id"] = session_id
                event["working_project"] = None
                await websocket.send_text(json.dumps(event))
            elif etype == "error":
                await websocket.send_text(json.dumps(event))
        return full_parts

    # в”Ђв”Ђ WebSocket /ws/chat в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

    async def _generate_session_name(ws, sm, session_id, text, router, llm_gateway):
        try:
            request_id = uuid.uuid4().hex
            name = await sm.generate_session_name(
                text,
                llm_gateway,
                session_id=session_id,
                request_id=request_id,
            )
            if name:
                await sm.rename_session(session_id, name)
                safe_bg(
                    build_session_links(session_id, sm, router, llm_gateway),
                    "session_links",
                )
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

    async def _stream_provider_api(
        websocket,
        *,
        content: str,
        cancel_event: asyncio.Event,
        sm,
        session_id: str,
        user_message_id: int,
        execution_config: ChatExecutionConfig,
        router_decision: dict[str, Any] | None = None,
    ) -> list[str]:
        full_response_parts: list[str] = []
        provider_tools: list[str] = []
        chunk_count = 0

        async for chunk in orchestrator.process_message_stream(
            content,
            cancel_check=lambda: cancel_event.is_set(),
            force_light=execution_config.force_light,
            forced_provider=execution_config.selected_provider,
            forced_model=execution_config.selected_model,
        ):
            chunk_count += 1
            logger.debug(
                "ws_chat provider_api mode=%s chunk #%d len=%d: %s",
                execution_config.mode,
                chunk_count,
                len(chunk),
                chunk[:120].replace("\n", "\\n"),
            )
            error_events = _ERROR_RE.findall(chunk)
            if error_events:
                for error_msg in error_events:
                    await websocket.send_text(
                        json.dumps({"type": "error", "message": error_msg})
                    )
                continue

            activity_events = _ACTIVITY_LOG_RE.findall(chunk)
            if activity_events:
                for raw in activity_events:
                    try:
                        parsed = json.loads(raw)
                    except Exception:
                        parsed = {"raw": raw}
                    await websocket.send_text(
                        json.dumps({"type": "activity_log", "data": parsed})
                    )
                chunk = _ACTIVITY_LOG_RE.sub("", chunk)
                if not chunk.strip():
                    continue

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

            plan_events = _PLAN_EVENT_RE.findall(chunk)
            if plan_events:
                for event_type, event_data in plan_events:
                    await websocket.send_text(
                        json.dumps({"type": event_type.lower(), "data": event_data})
                    )
                clean = _PLAN_EVENT_RE.sub("", chunk).strip()
                if clean:
                    tool_names = _TOOL_MARKER_RE.findall(clean)
                    if tool_names:
                        provider_tools.extend(tool_names)
                        for name in tool_names:
                            await websocket.send_text(
                                json.dumps({"type": "tool", "name": name})
                            )
                    else:
                        full_response_parts.append(clean)
                        await websocket.send_text(
                            json.dumps({"type": "chunk", "data": clean})
                        )
                continue

            tool_names = _TOOL_MARKER_RE.findall(chunk)
            if tool_names:
                provider_tools.extend(tool_names)
                for name in tool_names:
                    await websocket.send_text(json.dumps({"type": "tool", "name": name}))
            else:
                full_response_parts.append(chunk)
                await websocket.send_text(json.dumps({"type": "chunk", "data": chunk}))

        stats = orchestrator.get_session_stats()
        ctx_win = getattr(orchestrator, "_last_context_window", 0)
        last_in = getattr(orchestrator, "_last_input_tokens", 0)
        ctx_pct = min(round(last_in / ctx_win * 100), 100) if ctx_win else 0
        message_metadata = _build_session_message_metadata_from_execution(
            execution_config,
            backend=Backend.PROVIDER_API.value,
            provider=stats.get("last_provider", ""),
            model=stats.get("last_model", ""),
            total_tokens=stats.get("total_tokens", 0),
            input_tokens=stats.get("input_tokens", 0),
            output_tokens=stats.get("output_tokens", 0),
            tools=provider_tools,
            router_decision=router_decision,
        )
        if sm and session_id:
            full_response = "".join(full_response_parts)
            await sm.update_message_metadata(user_message_id, message_metadata)
            await sm.add_message(
                session_id,
                "assistant",
                full_response,
                metadata=message_metadata,
            )
            session_info = await sm.get_session(session_id)
            is_first = session_info and session_info["message_count"] <= 2
            if is_first:
                safe_bg(
                    _generate_session_name(
                        websocket,
                        sm,
                        session_id,
                        content,
                        orchestrator.router,
                        orchestrator.llm_gateway,
                    ),
                    "gen_session_name",
                )
        done_payload = {
            "type": "done",
            "session_id": session_id,
            "backend": Backend.PROVIDER_API.value,
            "mode": execution_config.mode,
            "model": stats.get("last_model", ""),
            "provider": stats.get("last_provider", ""),
            "total_tokens": stats.get("total_tokens", 0),
            "input_tokens": stats.get("input_tokens", 0),
            "output_tokens": stats.get("output_tokens", 0),
            "context_pct": ctx_pct,
            "tools": _unique_tool_names(provider_tools),
            "request_id": execution_config.request_id,
            "selected_provider": execution_config.selected_provider,
            "selected_model": execution_config.selected_model,
        }
        if router_decision:
            done_payload["router_decision"] = router_decision
        wp_root = getattr(orchestrator.context, "_working_project_root", "")
        wp_md = getattr(orchestrator.context, "_working_project_md", "")
        if wp_root and wp_md:
            done_payload["working_project"] = {
                "path": os.path.normpath(wp_root),
                "name": os.path.basename(os.path.normpath(wp_root)),
                "has_docs": True,
            }
        else:
            done_payload["working_project"] = None
        await websocket.send_text(json.dumps(done_payload))
        return full_response_parts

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

                if msg.get("type") == "ping":
                    await websocket.send_text(json.dumps({"type": "pong"}))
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

                    mode = await _ensure_user_mode_loaded(app)
                    model_selection = await _ensure_chat_model_selection_loaded(
                        app, orchestrator.router
                    )
                    execution_config = _build_chat_execution_config(
                        mode=mode,
                        request_id=uuid.uuid4().hex,
                        model_selection=model_selection,
                    )
                    user_message_id = 0
                    if sm and session_id:
                        user_message_id = await sm.add_message(
                            session_id,
                            "user",
                            content,
                            metadata=_build_session_message_metadata_from_execution(
                                execution_config,
                                backend=_initial_backend_for_mode(execution_config.mode),
                            ),
                        )

                    full_response_parts: list[str] = []
                    try:
                        execution_decision = await _resolve_chat_execution_decision(
                            app,
                            content=content,
                            execution_config=execution_config,
                        )
                        if sm and user_message_id:
                            await sm.update_message_metadata(
                                user_message_id,
                                _build_session_message_metadata_from_execution(
                                    execution_config,
                                    backend=execution_decision.backend.value,
                                    router_decision=execution_decision.router_decision,
                                ),
                            )

                        if execution_config.mode == "auto":
                            await websocket.send_text(
                                json.dumps(
                                    {
                                        "type": "router_decision",
                                        "backend": execution_decision.backend.value,
                                        "category": execution_decision.route_category,
                                        "confidence": execution_decision.route_confidence,
                                        "reasoning": execution_decision.route_reasoning,
                                        "request_id": execution_config.request_id,
                                    }
                                )
                            )

                        if execution_decision.backend in _CLI_BACKEND_TO_BRIDGE_TYPE:
                            bridge = await _get_or_create_bridge(execution_decision.backend)
                            if bridge is None:
                                raise RuntimeError(
                                    f"Backend bridge is unavailable: {execution_decision.backend.value}"
                                )
                            bridge_type = _CLI_BACKEND_TO_BRIDGE_TYPE[
                                execution_decision.backend
                            ]
                            full_response_parts = await _stream_bridge(
                                websocket,
                                bridge,
                                content,
                                sm,
                                session_id,
                                bridge_type,
                                execution_config=execution_config,
                                user_message_id=user_message_id,
                                router_decision=execution_decision.router_decision,
                            )
                        else:
                            full_response_parts = await _stream_provider_api(
                                websocket,
                                content=content,
                                cancel_event=cancel_event,
                                sm=sm,
                                session_id=session_id,
                                user_message_id=user_message_id,
                                execution_config=execution_config,
                                router_decision=execution_decision.router_decision,
                            )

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

    # в”Ђв”Ђ REST GET endpoints в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

    _ORCHESTRATOR_MODES = {
        "task_chain",
        "pipeline",
        "orchestration",
        "agentic_loop",
    }

    def _parse_orchestrator_run_payload(raw_body: dict) -> tuple[dict, str | None]:
        if not isinstance(raw_body, dict):
            return {}, "Request body must be a JSON object"
        mode = str(raw_body.get("mode", "task_chain") or "task_chain").strip()
        goal = str(raw_body.get("goal", "") or "").strip()
        agents = raw_body.get("agents", [])
        session_id = str(raw_body.get("session_id", "") or "").strip()
        run_id = str(raw_body.get("run_id") or uuid.uuid4())
        max_rounds_raw = raw_body.get("max_rounds", 3)
        apply_changes_raw = raw_body.get("apply_changes", False)

        if not goal:
            return {}, "Goal is required"
        if mode not in _ORCHESTRATOR_MODES:
            return {}, f"Unsupported mode: {mode}"
        if not isinstance(agents, list) or not agents:
            return {}, "At least one agent is required"
        if any(not isinstance(agent, dict) for agent in agents):
            return {}, "Agents must be an array of objects"

        if isinstance(apply_changes_raw, bool):
            apply_changes = apply_changes_raw
        else:
            apply_changes = str(apply_changes_raw).strip().lower() in {
                "1",
                "true",
                "yes",
                "on",
            }

        try:
            max_rounds = int(max_rounds_raw)
        except Exception:
            max_rounds = 3
        max_rounds = max(1, min(max_rounds, 10))

        return {
            "mode": mode,
            "goal": goal,
            "agents": agents,
            "session_id": session_id,
            "run_id": run_id,
            "max_rounds": max_rounds,
            "apply_changes": apply_changes,
        }, None

    @app.websocket("/ws/orchestrator")
    async def ws_orchestrator(websocket: WebSocket):
        token = websocket.query_params.get("token", "")
        if auth_token and token != auth_token:
            await websocket.close(code=4001)
            return

        await websocket.accept()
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

                msg_type = msg.get("type", "")

                # Handle cancel command
                if msg_type == "cancel":
                    cancel_run_id = str(msg.get("run_id", "")).strip()
                    if cancel_run_id:
                        mo = app.state.multi_orchestrator
                        cancelled = mo.cancel_run(cancel_run_id)
                        await websocket.send_text(
                            json.dumps(
                                {
                                    "type": "cancel_ack",
                                    "run_id": cancel_run_id,
                                    "ok": cancelled,
                                }
                            )
                        )
                    continue

                if msg_type != "run":
                    await websocket.send_text(
                        json.dumps(
                            {
                                "type": "error",
                                "message": "Unsupported message type for /ws/orchestrator",
                            }
                        )
                    )
                    continue

                payload, validation_error = _parse_orchestrator_run_payload(msg)
                if validation_error:
                    await websocket.send_text(
                        json.dumps(
                            {
                                "type": "error",
                                "code": "validation_error",
                                "message": validation_error,
                            }
                        )
                    )
                    continue

                goal = payload["goal"]
                mode = payload["mode"]
                agents = payload["agents"]
                session_id = payload["session_id"]
                run_id = payload["run_id"]
                max_rounds = payload["max_rounds"]
                apply_changes = payload["apply_changes"]

                sm = app.state.session_manager
                if sm:
                    if session_id:
                        existing = await sm.get_session(session_id)
                        if existing is None:
                            session_id = await sm.create_session()
                    else:
                        session_id = await sm.create_session()
                else:
                    session_id = ""

                store = app.state.orchestrator_store
                await store.create_run(
                    mode=mode,
                    goal=goal,
                    agents=agents if isinstance(agents, list) else [],
                    max_rounds=max_rounds,
                    session_id=session_id or None,
                    run_id=run_id,
                )

                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "run_accepted",
                            "run_id": run_id,
                            "session_id": session_id or None,
                            "mode": mode,
                            "apply_changes": apply_changes,
                        }
                    )
                )

                claude_settings = await _load_claude_settings()
                codex_settings = await _load_codex_settings()
                cursor_settings = await _load_cursor_settings()
                cli_settings = {
                    "claude_model": claude_settings.get("model", ""),
                    "claude_allowed_tools": claude_settings.get("allowed_tools", []),
                    "codex_model": codex_settings.get("model", ""),
                    "codex_sandbox": codex_settings.get("sandbox", "workspace-write"),
                    "codex_approval": codex_settings.get("approval", "never"),
                    "codex_working_dir": codex_settings.get("working_dir", ""),
                    "cursor_model": cursor_settings.get("model", ""),
                    "cursor_cmd": cursor_settings.get("cmd", "agent"),
                    "cursor_print_mode": cursor_settings.get("print_mode", True),
                    "cursor_working_dir": cursor_settings.get("working_dir", ""),
                }

                # Background task to receive cancel messages while streaming
                async def _ws_cancel_listener():
                    try:
                        while True:
                            raw_inner = await websocket.receive_text()
                            try:
                                inner_msg = json.loads(raw_inner)
                            except json.JSONDecodeError:
                                continue
                            if inner_msg.get("type") == "cancel":
                                cid = str(inner_msg.get("run_id", "")).strip()
                                if cid:
                                    mo = app.state.multi_orchestrator
                                    ok = mo.cancel_run(cid)
                                    await websocket.send_text(
                                        json.dumps(
                                            {
                                                "type": "cancel_ack",
                                                "run_id": cid,
                                                "ok": ok,
                                            }
                                        )
                                    )
                    except (WebSocketDisconnect, Exception):
                        pass

                cancel_listener = asyncio.create_task(_ws_cancel_listener())
                observed_steps = 0
                try:
                    async for event in app.state.multi_orchestrator.run_stream(
                        mode=mode,
                        goal=goal,
                        agents=agents if isinstance(agents, list) else [],
                        max_rounds=max_rounds,
                        apply_changes=apply_changes,
                        cli_settings=cli_settings,
                        run_id=run_id,
                    ):
                        etype = str(event.get("type", "") or "event")
                        if etype == "step_done":
                            observed_steps += 1
                        event["session_id"] = session_id or None
                        # Don't persist high-frequency live output events to DB
                        if etype != "agent_output":
                            await store.append_event(run_id, etype, event)
                        if etype == "run_done":
                            await store.complete_run(
                                run_id,
                                final_output=str(event.get("final_output", "") or ""),
                                steps_count=int(event.get("steps_count", 0) or 0),
                                status="completed",
                                error_message="",
                            )
                        elif etype == "cancelled":
                            cancel_message = str(
                                event.get("final_output")
                                or event.get("message")
                                or "orchestrator cancelled"
                            )
                            await store.complete_run(
                                run_id,
                                status="cancelled",
                                final_output=cancel_message,
                                steps_count=int(
                                    event.get("steps_count", observed_steps)
                                    or observed_steps
                                ),
                                error_message=cancel_message,
                            )
                        elif etype == "error":
                            error_text = str(
                                event.get("final_output")
                                or event.get("message")
                                or "orchestrator error"
                            )
                            await store.complete_run(
                                run_id,
                                status="failed",
                                final_output=error_text,
                                steps_count=int(
                                    event.get("steps_count", observed_steps)
                                    or observed_steps
                                ),
                                error_message=error_text,
                            )
                        await websocket.send_text(json.dumps(event))
                finally:
                    cancel_listener.cancel()
        except WebSocketDisconnect:
            pass

    # Status/health/models-test routes extracted
    register_status_model_routes(app, auth_dep)

    # Content/memory/session/mode routes extracted
    register_content_memory_routes(app, auth_dep)

    @app.get("/api/chat/model-selection")
    async def get_chat_model_selection(_=Depends(auth_dep)):
        selection = await _ensure_chat_model_selection_loaded(app, orchestrator.router)
        mode = await _ensure_user_mode_loaded(app)
        execution_config = _build_chat_execution_config(
            mode=mode,
            request_id="",
            model_selection=selection,
        )
        return {
            "provider": selection.get("provider", ""),
            "model": selection.get("model", ""),
            "manual": execution_config.manual_model_forced,
            "chat_execution_config": _chat_execution_config_payload(execution_config),
        }

    @app.put("/api/chat/model-selection")
    async def put_chat_model_selection(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        provider = str(body.get("provider", "") or "").strip()
        model = str(body.get("model", "") or "").strip()
        if bool(provider) != bool(model):
            raise HTTPException(
                status_code=400,
                detail="provider and model must be set together or both empty",
            )
        normalized = _normalize_chat_model_selection(
            {"provider": provider, "model": model},
            orchestrator.router,
        )
        if provider and model and not (normalized["provider"] and normalized["model"]):
            raise HTTPException(
                status_code=400,
                detail="Selected provider/model is unavailable or invalid",
            )

        await _save_monitor_json_config("__chat_model_selection", normalized)
        app.state.chat_model_selection = dict(normalized)
        app.state._chat_model_selection_loaded = True
        mode = await _ensure_user_mode_loaded(app)
        execution_config = _build_chat_execution_config(
            mode=mode,
            request_id="",
            model_selection=normalized,
        )
        return {
            "ok": True,
            "provider": normalized["provider"],
            "model": normalized["model"],
            "manual": execution_config.manual_model_forced,
            "chat_execution_config": _chat_execution_config_payload(execution_config),
        }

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

    @app.get("/api/codex/settings")
    async def get_codex_settings(_=Depends(auth_dep)):
        data = await _load_codex_settings()
        bridge = CodexBridge(
            model=data["model"],
            sandbox=data["sandbox"],
            approval=data["approval"],
            working_dir=data["working_dir"],
        )
        data["connected"] = bridge.is_available
        models_result = await bridge.list_models()
        data["available_models"] = models_result.get("models", [])
        if not models_result.get("ok"):
            data["models_error"] = str(models_result.get("error", "unknown error"))
        return data

    @app.put("/api/codex/settings")
    async def put_codex_settings(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        current = await _load_codex_settings()

        if "model" in body:
            current["model"] = str(body["model"] or "")
        if "sandbox" in body:
            sandbox = str(body["sandbox"] or "")
            if sandbox in ("read-only", "workspace-write", "danger-full-access"):
                current["sandbox"] = sandbox
        if "approval" in body:
            approval = str(body["approval"] or "")
            if approval in ("untrusted", "on-request", "never"):
                current["approval"] = approval
        if "working_dir" in body:
            current["working_dir"] = str(body["working_dir"] or "")

        await _save_monitor_json_config("__codex_settings", current)
        app.state.codex_bridge = None
        return {"ok": True, **current}

    @app.post("/api/codex/test")
    async def test_codex(_=Depends(auth_dep)):
        cds = await _load_codex_settings()
        bridge = CodexBridge(
            model=cds["model"],
            sandbox=cds["sandbox"],
            approval=cds["approval"],
            working_dir=cds["working_dir"],
        )
        return await bridge.test_connection()

    @app.post("/api/codex/reconnect")
    async def reconnect_codex(_=Depends(auth_dep)):
        app.state.codex_bridge = None
        return {"ok": True}

    @app.get("/api/cursor/settings")
    async def get_cursor_settings(_=Depends(auth_dep)):
        data = await _load_cursor_settings()
        bridge = CursorBridge(
            model=data["model"],
            cmd=data["cmd"],
            print_mode=data["print_mode"],
            working_dir=data["working_dir"],
        )
        data["connected"] = bridge.is_available
        models_result = await bridge.list_models()
        data["available_models"] = models_result.get("models", [])
        if not models_result.get("ok"):
            data["models_error"] = str(models_result.get("error", "unknown error"))
        return data

    @app.put("/api/cursor/settings")
    async def put_cursor_settings(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        current = await _load_cursor_settings()

        if "model" in body:
            current["model"] = str(body["model"] or "")
        if "cmd" in body:
            current["cmd"] = str(body["cmd"] or "agent").strip() or "agent"
        if "print_mode" in body:
            raw = body.get("print_mode")
            if isinstance(raw, bool):
                current["print_mode"] = raw
            else:
                current["print_mode"] = str(raw).strip().lower() in {
                    "1",
                    "true",
                    "yes",
                    "on",
                }
        if "working_dir" in body:
            current["working_dir"] = str(body["working_dir"] or "")

        await _save_monitor_json_config("__cursor_settings", current)
        app.state.cursor_bridge = None
        return {"ok": True, **current}

    @app.post("/api/cursor/test")
    async def test_cursor(_=Depends(auth_dep)):
        cs = await _load_cursor_settings()
        bridge = CursorBridge(
            model=cs["model"],
            cmd=cs["cmd"],
            print_mode=cs["print_mode"],
            working_dir=cs["working_dir"],
        )
        return await bridge.test_connection()

    @app.post("/api/cursor/reconnect")
    async def reconnect_cursor(_=Depends(auth_dep)):
        app.state.cursor_bridge = None
        return {"ok": True}

    # в”Ђв”Ђ GitHub CLI в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

    @app.get("/api/github/settings")
    async def get_github_settings(_=Depends(auth_dep)):
        data = await _load_github_settings()
        bridge = GitHubCliBridge(working_dir=data["working_dir"])
        data["connected"] = bridge.is_available
        test_result = await bridge.test_connection()
        if test_result.get("ok"):
            data["auth_status"] = test_result.get("status", "")
        return data

    @app.put("/api/github/settings")
    async def put_github_settings(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        current = await _load_github_settings()

        if "working_dir" in body:
            current["working_dir"] = str(body["working_dir"] or "")

        await _save_monitor_json_config("__github_settings", current)
        return {"ok": True, **current}

    @app.post("/api/github/test")
    async def test_github(_=Depends(auth_dep)):
        gs = await _load_github_settings()
        bridge = GitHubCliBridge(working_dir=gs["working_dir"])
        return await bridge.test_connection()

    @app.post("/api/github/reconnect")
    async def reconnect_github(_=Depends(auth_dep)):
        return {"ok": True}

    @app.get("/api/orchestrator/roles")
    async def get_orchestrator_roles(_=Depends(auth_dep)):
        mo = app.state.multi_orchestrator
        return {"roles": mo.list_roles()}

    @app.get("/api/orchestrator/templates")
    async def get_orchestrator_templates(_=Depends(auth_dep)):
        mo = app.state.multi_orchestrator
        return {"templates": mo.get_templates()}

    @app.post("/api/orchestrator/recommend")
    async def recommend_orchestrator_mode(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        goal = str(body.get("goal", "")).strip()
        mo = app.state.multi_orchestrator
        return mo.recommend_mode(goal)

    @app.post("/api/orchestrator/clarify")
    async def check_orchestrator_clarification(request: Request, _=Depends(auth_dep)):
        """Smart clarification check with optional user answers (like Claude CODE).

        Request body:
        {
            "goal": "the task description",
            "answers": {
                "q0": "user's answer to question 0",
                "q1": "user's answer to question 1"
            }
        }

        Returns: {needs_clarification, questions, proceed, enriched_goal, rationale}
        If user provided answers, they're incorporated into enriched_goal for decomposition.
        """
        body = await request.json()
        goal = str(body.get("goal", "")).strip()
        user_answers = body.get("answers", {})
        if not isinstance(user_answers, dict):
            user_answers = {}

        if not goal:
            return {
                "needs_clarification": False,
                "questions": [],
                "proceed": True,
                "enriched_goal": "",
                "rationale": "",
            }

        mo = app.state.multi_orchestrator
        return await mo.check_clarification(goal, user_answers=user_answers)

    @app.post("/api/orchestrator/decompose")
    async def decompose_orchestrator_goal(request: Request, _=Depends(auth_dep)):
        """Smart auto-decomposition: analyzes the goal via LLM and returns
        optimal mode, agents, max_rounds, reasoning, and complexity.

        Request body:
        {
            "goal": "the task description",
            "enriched_goal": "optional: goal with clarifications already included"
        }

        If enriched_goal is provided (from check_clarification with user answers),
        it will be used instead of goal for decomposition.
        """
        body = await request.json()
        goal = str(body.get("goal", "")).strip()
        enriched_goal = str(body.get("enriched_goal", "")).strip()

        # Use enriched_goal if provided (contains user's answers to clarification questions)
        decompose_goal = enriched_goal if enriched_goal else goal

        if not decompose_goal:
            return {"error": "Goal is required", "auto": False}
        mo = app.state.multi_orchestrator
        result = await mo.auto_decompose(decompose_goal)
        return result

    @app.post("/api/orchestrator/complexity")
    async def estimate_orchestrator_complexity(request: Request, _=Depends(auth_dep)):
        """Quick complexity estimate without full LLM decomposition."""
        body = await request.json()
        goal = str(body.get("goal", "")).strip()
        if not goal:
            return {"score": 0, "factors": [], "domains": [], "suggested_agents": 2}
        mo = app.state.multi_orchestrator
        return mo.estimate_complexity(goal)

    @app.post("/api/orchestrator/cancel")
    async def cancel_orchestrator_run(request: Request, _=Depends(auth_dep)):
        """Cancel a running orchestration by run_id."""
        body = await request.json()
        run_id = str(body.get("run_id", "")).strip()
        if not run_id:
            return {"ok": False, "error": "run_id is required"}
        mo = app.state.multi_orchestrator
        cancelled = mo.cancel_run(run_id)
        if cancelled:
            store = app.state.orchestrator_store
            await store.complete_run(
                run_id,
                status="cancelled",
                final_output="",
                steps_count=0,
                error_message="РћС‚РјРµРЅРµРЅРѕ РїРѕР»СЊР·РѕРІР°С‚РµР»РµРј",
            )
        return {"ok": cancelled, "run_id": run_id}

    @app.get("/api/orchestrator/active")
    async def get_active_orchestrator_runs(_=Depends(auth_dep)):
        """List currently active orchestrator runs."""
        mo = app.state.multi_orchestrator
        return {"runs": mo.get_active_runs()}

    @app.get("/api/orchestrator/settings")
    async def get_orchestrator_settings(_=Depends(auth_dep)):
        """Return current auto-decomposition settings (loaded from DB on each call)."""
        mo = getattr(app.state, "multi_orchestrator", None)
        if mo is None:
            raise HTTPException(status_code=503, detail="Orchestrator not initialized")
        # Load persisted settings from DB and sync to orchestrator
        persisted = await _load_orchestrator_decompose_settings()
        mo._load_decompose_settings(persisted=persisted)
        return {"settings": mo.get_decompose_settings()}

    @app.put("/api/orchestrator/settings")
    async def update_orchestrator_settings(request: Request, _=Depends(auth_dep)):
        """Update auto-decomposition settings and persist to DB."""
        mo = getattr(app.state, "multi_orchestrator", None)
        if mo is None:
            raise HTTPException(status_code=503, detail="Orchestrator not initialized")
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid JSON body")
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="Expected JSON object")
        updated = mo.update_decompose_settings(body)
        # Persist to DB so settings survive restart
        await _save_orchestrator_decompose_settings(updated)
        return {"settings": updated}

    @app.get("/api/orchestrator/decompose-providers")
    async def list_decompose_providers(_=Depends(auth_dep)):
        """List all providers available for decomposition (API + CLI)."""
        mo = getattr(app.state, "multi_orchestrator", None)
        if mo is None:
            raise HTTPException(status_code=503, detail="Orchestrator not initialized")

        providers = [
            {"id": "auto", "name": "РђРІС‚Рѕ (СЂРѕСѓС‚РµСЂ)", "type": "auto", "available": True}
        ]

        # API providers from router
        for name in sorted(mo.router.providers.keys()):
            prov = mo.router.providers[name]
            providers.append(
                {
                    "id": name,
                    "name": name,
                    "type": "api",
                    "available": prov.is_available(),
                }
            )

        # CLI providers
        for cli_id, display in [
            ("claude_code_cli", "Claude Code"),
            ("codex_cli", "Codex CLI"),
            ("copilot_cli", "Copilot CLI"),
            ("cursor_cli", "Cursor CLI"),
        ]:
            try:
                if cli_id == "claude_code_cli":
                    avail = ClaudeBridge().is_available
                elif cli_id == "codex_cli":
                    avail = CodexBridge().is_available
                elif cli_id == "copilot_cli":
                    avail = CopilotBridge().is_available
                else:
                    avail = CursorBridge().is_available
            except Exception:
                avail = False
            providers.append(
                {"id": cli_id, "name": display, "type": "cli", "available": avail}
            )

        return {"providers": providers}

    @app.get("/api/orchestrator/runs")
    async def get_orchestrator_runs(
        session_id: str = "",
        limit: int = Query(30, ge=1, le=200),
        _=Depends(auth_dep),
    ):
        store = app.state.orchestrator_store
        runs = await store.list_runs(
            session_id=(session_id.strip() or None),
            limit=limit,
        )
        return {"runs": runs}

    @app.get("/api/orchestrator/runs/{run_id}")
    async def get_orchestrator_run(run_id: str, _=Depends(auth_dep)):
        store = app.state.orchestrator_store
        run = await store.get_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        return run

    @app.get("/api/orchestrator/runs/{run_id}/events")
    async def get_orchestrator_run_events(
        run_id: str,
        limit: int = Query(1000, ge=1, le=5000),
        _=Depends(auth_dep),
    ):
        store = app.state.orchestrator_store
        run = await store.get_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        events = await store.get_events(run_id, limit=limit)
        return {"run": run, "events": events}

    _ORCH_ERROR_KEYS = (
        "id",
        "run_id",
        "agent_name",
        "backend",
        "model",
        "error_kind",
        "error_message",
        "llm_analysis",
        "created_at",
    )

    @app.get("/api/orchestrator/errors")
    async def get_orchestrator_errors(_=Depends(auth_dep)):
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT id, run_id, agent_name, backend, model, error_kind, "
                "error_message, llm_analysis, created_at "
                "FROM orchestrator_errors ORDER BY id DESC LIMIT 50"
            )
            rows = await cursor.fetchall()
            return {"errors": [dict(zip(_ORCH_ERROR_KEYS, row)) for row in rows]}
        except Exception:
            return {"errors": []}
        finally:
            await db.close()

    @app.get("/api/orchestrator/errors/{run_id}")
    async def get_orchestrator_errors_by_run(run_id: str, _=Depends(auth_dep)):
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT id, run_id, agent_name, backend, model, error_kind, "
                "error_message, llm_analysis, created_at "
                "FROM orchestrator_errors WHERE run_id = ? ORDER BY id",
                (run_id,),
            )
            rows = await cursor.fetchall()
            return {
                "run_id": run_id,
                "errors": [dict(zip(_ORCH_ERROR_KEYS, row)) for row in rows],
            }
        except Exception:
            return {"run_id": run_id, "errors": []}
        finally:
            await db.close()

    @app.get("/api/orchestrator/latest")
    async def get_orchestrator_latest(session_id: str, _=Depends(auth_dep)):
        if not session_id.strip():
            raise HTTPException(status_code=400, detail="session_id is required")
        store = app.state.orchestrator_store
        run = await store.get_latest_run(session_id.strip())
        if not run:
            return {"run": None, "events": []}
        events = await store.get_events(run["id"], limit=1000)
        return {"run": run, "events": events}

    @app.post("/api/orchestrator/run")
    async def run_orchestrator(request: Request, _=Depends(auth_dep)):
        body = await request.json()
        payload, validation_error = _parse_orchestrator_run_payload(body)
        if validation_error:
            raise HTTPException(status_code=422, detail=validation_error)

        mode = payload["mode"]
        goal = payload["goal"]
        agents = payload["agents"]
        session_id = payload["session_id"]
        run_id = payload["run_id"]
        max_rounds = payload["max_rounds"]
        apply_changes = payload["apply_changes"]

        claude_settings = await _load_claude_settings()
        codex_settings = await _load_codex_settings()
        cursor_settings = await _load_cursor_settings()
        cli_settings = {
            "claude_model": claude_settings.get("model", ""),
            "claude_allowed_tools": claude_settings.get("allowed_tools", []),
            "codex_model": codex_settings.get("model", ""),
            "codex_sandbox": codex_settings.get("sandbox", "workspace-write"),
            "codex_approval": codex_settings.get("approval", "never"),
            "codex_working_dir": codex_settings.get("working_dir", ""),
            "cursor_model": cursor_settings.get("model", ""),
            "cursor_cmd": cursor_settings.get("cmd", "agent"),
            "cursor_print_mode": cursor_settings.get("print_mode", True),
            "cursor_working_dir": cursor_settings.get("working_dir", ""),
        }

        sm = app.state.session_manager
        if sm:
            if session_id:
                existing = await sm.get_session(session_id)
                if existing is None:
                    session_id = await sm.create_session()
            else:
                session_id = await sm.create_session()
        else:
            session_id = ""

        store = app.state.orchestrator_store
        await store.create_run(
            mode=mode,
            goal=goal,
            agents=agents if isinstance(agents, list) else [],
            max_rounds=max_rounds,
            session_id=session_id or None,
            run_id=run_id,
        )

        steps = []
        final_event = {}
        async for event in app.state.multi_orchestrator.run_stream(
            mode=mode,
            goal=goal,
            agents=agents if isinstance(agents, list) else [],
            max_rounds=max_rounds,
            apply_changes=apply_changes,
            cli_settings=cli_settings,
            run_id=run_id,
        ):
            etype = event.get("type")
            event["session_id"] = session_id or None
            # Skip high-frequency live output events from DB persistence
            if etype == "agent_output":
                continue
            await store.append_event(run_id, str(etype or "event"), event)
            if etype == "step_done":
                steps.append(event)
            elif etype == "run_done":
                final_event = event
                await store.complete_run(
                    run_id,
                    final_output=str(event.get("final_output", "") or ""),
                    steps_count=int(event.get("steps_count", 0) or 0),
                    status="completed",
                    error_message="",
                )
            elif etype == "cancelled":
                cancel_message = str(
                    event.get("final_output")
                    or event.get("message")
                    or "orchestrator cancelled"
                )
                await store.complete_run(
                    run_id,
                    status="cancelled",
                    final_output=cancel_message,
                    steps_count=int(event.get("steps_count", len(steps)) or len(steps)),
                    error_message=cancel_message,
                )
                raise HTTPException(status_code=409, detail=cancel_message)
            elif etype == "error":
                error_text = str(
                    event.get("final_output")
                    or event.get("message")
                    or "orchestrator error"
                )
                await store.complete_run(
                    run_id,
                    status="failed",
                    final_output=error_text,
                    steps_count=int(event.get("steps_count", len(steps)) or len(steps)),
                    error_message=error_text,
                )
                raise HTTPException(status_code=500, detail=error_text)
        return {
            "ok": True,
            "run_id": run_id,
            "session_id": session_id or None,
            "apply_changes": apply_changes,
            "steps": steps,
            "result": final_event,
        }

    # в”Ђв”Ђ Weather widget в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ
    def _wind_direction_abbr(deg: float | int | None) -> str:
        """Convert wind direction degrees to compass abbreviation."""
        if deg is None:
            return "?"
        dirs = [
            "N",
            "NNE",
            "NE",
            "ENE",
            "E",
            "ESE",
            "SE",
            "SSE",
            "S",
            "SSW",
            "SW",
            "WSW",
            "W",
            "WNW",
            "NW",
            "NNW",
        ]
        return dirs[round(deg / 22.5) % 16]

    _wttr_cache: dict = {}

    @app.get("/api/weather")
    async def get_weather_widget(
        city: str | None = Query(default=None),
        request: Request = None,
        _=Depends(auth_dep),
    ):
        target_city = city or "Yekaterinburg"

        cache_key = target_city.lower().strip()
        cached = _wttr_cache.get(cache_key)
        if cached and (datetime.now() - cached["ts"]).total_seconds() < 1800:
            return cached["data"]

        try:
            async with httpx.AsyncClient(timeout=10) as hc:
                # Geocode city name to coordinates
                geo_resp = await hc.get(
                    "https://geocoding-api.open-meteo.com/v1/search",
                    params={
                        "name": target_city,
                        "count": 1,
                        "language": "en",
                        "format": "json",
                    },
                )
                geo_resp.raise_for_status()
                geo_data = geo_resp.json()

                if not geo_data.get("results"):
                    raise ValueError(f"City '{target_city}' not found")

                location = geo_data["results"][0]
                lat, lon = location["latitude"], location["longitude"]
                display_name = f"{location.get('name', target_city)}, {location.get('country', '')}"

                # Get weather data from Open-Meteo
                weather_resp = await hc.get(
                    "https://api.open-meteo.com/v1/forecast",
                    params={
                        "latitude": lat,
                        "longitude": lon,
                        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,cloud_cover,wind_speed_10m,wind_direction_10m",
                        "timezone": "auto",
                    },
                )
                weather_resp.raise_for_status()
                weather_data = weather_resp.json()

            cur = weather_data["current"]

            # WMO weather code descriptions
            wmo_descriptions = {
                0: "Clear sky",
                1: "Mainly clear",
                2: "Partly cloudy",
                3: "Overcast",
                45: "Foggy",
                48: "Rime fog",
                51: "Light drizzle",
                53: "Drizzle",
                55: "Dense drizzle",
                61: "Slight rain",
                63: "Moderate rain",
                65: "Heavy rain",
                71: "Slight snow",
                73: "Moderate snow",
                75: "Heavy snow",
                80: "Rain showers",
                81: "Moderate showers",
                82: "Heavy showers",
                95: "Thunderstorm",
            }

            weather_code = int(cur.get("weather_code", 0))
            description = wmo_descriptions.get(weather_code, f"Code {weather_code}")

            result = {
                "city": display_name,
                "temp_c": round(cur["temperature_2m"]),
                "feels_like_c": round(cur["apparent_temperature"]),
                "description": description,
                "weather_code": weather_code,
                "humidity": int(cur["relative_humidity_2m"]),
                "wind_kmph": round(cur["wind_speed_10m"] * 3.6),
                "wind_dir": _wind_direction_abbr(cur.get("wind_direction_10m", 0)),
                "cloud_cover": int(cur.get("cloud_cover", 0)),
            }
            _wttr_cache[cache_key] = {"ts": datetime.now(), "data": result}
            return result
        except Exception as e:
            logger.warning(f"Weather widget fetch failed: {e}")
            raise HTTPException(
                status_code=503, detail=f"Weather service unavailable: {e}"
            )

    # в”Ђв”Ђ Memory в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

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

    # в”Ђв”Ђ Core Memory API в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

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

    # в”Ђв”Ђ Semantic Facts API в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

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

    # в”Ђв”Ђ Soul API в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

    @app.get("/api/soul")
    async def get_soul(_=Depends(auth_dep)):
        if not _soul_engine:
            return JSONResponse(
                {"error": "Soul engine not initialized"}, status_code=503
            )
        data = {
            "config": _soul_engine._soul_config,
            "relationship": _soul_engine._relationship,
        }
        return JSONResponse(data)

    @app.get("/api/rugad")
    async def get_rugad(_=Depends(auth_dep)):
        if not _rugad_engine:
            return JSONResponse(
                {"error": "RUGAD engine not initialized"}, status_code=503
            )
        return JSONResponse(_rugad_engine.get_public_state())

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

    # в”Ђв”Ђ Notes CRUD в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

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

    # в”Ђв”Ђ Prompts CRUD в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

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

    # в”Ђв”Ђ Reminders CRUD в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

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

    # в”Ђв”Ђ Models в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

    # Models admin routes extracted
    register_model_admin_routes(app, auth_dep)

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

    # в”Ђв”Ђ Tools в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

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

    # в”Ђв”Ђ MCP Servers в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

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

    # в”Ђв”Ђ Marketplace в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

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

    # в”Ђв”Ђ MCP Factory (custom server builder) в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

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

    # в”Ђв”Ђ Volume / Media (UI-only, no LLM tools) в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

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

    # в”Ђв”Ђ TTS в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

    # в”Ђв”Ђ Image analysis в”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђв”Ђ

    # Chat REST routes extracted
    register_chat_rest_routes(app, auth_dep)

    # Macro routes extracted from web_server.py
    register_macro_routes(app, auth_dep)

    # Budget routes extracted from web_server.py
    register_budget_routes(app, auth_dep)

    # Copilot routes extracted from web_server.py
    register_copilot_routes(app, auth_dep)

    # Graph routes extracted from web_server.py
    register_graph_routes(app, auth_dep)

    # System/workspace/hooks/pipelines/gamification routes extracted
    register_system_routes(app, auth_dep)

    # Log routes extracted from web_server.py
    register_log_routes(app, auth_dep)

    # PoE Intel routes вЂ” DISABLED
    # register_poe_intel_routes(app, auth_dep)

    @app.on_event("shutdown")
    async def _shutdown():
        """Graceful shutdown: cancel background tasks, close connections."""
        from utils.async_utils import cancel_all_bg_tasks

        logger.info("Shutting down NEXUS...")
        await cancel_all_bg_tasks()
        # Close notifier
        if app.state.notifier:
            try:
                await app.state.notifier.close()
            except Exception:
                pass
        # Close MCP connections
        if app.state.mcp_manager:
            try:
                await app.state.mcp_manager.close_all()
            except Exception:
                pass
        # Close DB pool
        try:
            from memory.db import close_pool

            await close_pool()
        except Exception:
            pass
        logger.info("NEXUS shutdown complete")

    if os.path.isdir(WEB_DIR):
        app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="static")

    return app


async def start_web_server(app, host: str = "0.0.0.0", port: int = 8765):
    config = uvicorn.Config(app, host=host, port=port, log_level="warning")
    server = uvicorn.Server(config)
    await server.serve()

