"""System API — workspace, git push, hooks, gamification."""

import asyncio
import json
import os
import subprocess

from fastapi import Depends, HTTPException, Query
from interfaces.api.models import (
    SetWorkspaceRequest,
    GitPushRequest,
    ToggleHookRequest,
    CreateHookRequest,
    RegisterProjectRequest,
)


_JSON_START_MARKER = "__NEXUS_JSON_START__"
_JSON_END_MARKER = "__NEXUS_JSON_END__"


def _extract_json_payload(stdout_text: str) -> dict | None:
    start_idx = stdout_text.find(_JSON_START_MARKER)
    if start_idx < 0:
        return None
    start_idx += len(_JSON_START_MARKER)
    end_idx = stdout_text.find(_JSON_END_MARKER, start_idx)
    if end_idx < 0:
        return None
    raw_payload = stdout_text[start_idx:end_idx].strip()
    if not raw_payload:
        return None
    try:
        payload = json.loads(raw_payload)
        return payload if isinstance(payload, dict) else None
    except json.JSONDecodeError:
        return None


def register_system_routes(app, auth_dep):
    git_push_lock = asyncio.Lock()

    @app.post("/api/nexus-md/refresh", dependencies=[Depends(auth_dep)])
    async def refresh_nexus_md():
        ctx = app.state.orchestrator.context
        ok = ctx.reload_project_knowledge()
        if ok:
            return {"status": "ok", "length": len(ctx._nexus_md)}
        return {
            "status": "error",
            "message": "CLAUDE.md/NEXUS.md not found or project root not set",
        }

    @app.get("/api/workspace", dependencies=[Depends(auth_dep)])
    async def get_workspace():
        ctx = app.state.orchestrator.context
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
    async def set_workspace(body: SetWorkspaceRequest):
        path = body.path.strip()
        if not os.path.isdir(path):
            raise HTTPException(status_code=400, detail="Directory not found")
        ctx = app.state.orchestrator.context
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
        ctx = app.state.orchestrator.context
        ctx.clear_workspace()
        return {"status": "ok"}

    @app.post("/api/workspace/browse", dependencies=[Depends(auth_dep)])
    async def browse_workspace():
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

    @app.post("/api/git/check-and-push", dependencies=[Depends(auth_dep)])
    async def git_check_and_push(body: GitPushRequest | None = None):
        message = (body.message if body else "").strip()

        if git_push_lock.locked():
            raise HTTPException(
                status_code=409,
                detail="Git check/push is already running. Wait for it to finish.",
            )

        project_root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
        script_path = os.path.join(project_root, "scripts", "check-and-push.ps1")
        if not os.path.isfile(script_path):
            raise HTTPException(
                status_code=500, detail="check-and-push script not found"
            )

        cmd = [
            "powershell",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            script_path,
            "-Json",
        ]
        if message:
            cmd.extend(["-Message", message])

        async with git_push_lock:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=project_root,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            stdout_raw, stderr_raw = await proc.communicate()

        stdout_text = (stdout_raw or b"").decode("utf-8", errors="replace")
        stderr_text = (stderr_raw or b"").decode("utf-8", errors="replace")
        payload = _extract_json_payload(stdout_text)

        if proc.returncode != 0:
            detail = ""
            if payload and isinstance(payload.get("report"), str):
                detail = payload["report"]
            if not detail and stderr_text.strip():
                detail = stderr_text.strip().splitlines()[-1]
            if not detail and stdout_text.strip():
                detail = stdout_text.strip().splitlines()[-1]
            if not detail:
                detail = "Security check / commit / push failed"
            raise HTTPException(status_code=500, detail=detail)

        if not payload:
            raise HTTPException(status_code=500, detail="Failed to parse script report")

        return payload

    @app.get("/api/providers/health", dependencies=[Depends(auth_dep)])
    async def get_providers_health():
        """Per-provider health: latency, error rate, cooldown, model count."""
        router = app.state.orchestrator.router
        import time

        now = time.time()
        providers = []
        for name, provider in router.providers.items():
            cooldown_until = router.cooldowns.get(name, 0)
            providers.append(
                {
                    "name": name,
                    "available": provider.is_available(),
                    "health": round(router._health.get(name, 1.0), 2),
                    "avg_latency_ms": round(router.get_avg_latency(name) * 1000),
                    "consecutive_failures": router._consec_failures.get(name, 0),
                    "on_cooldown": now < cooldown_until,
                    "cooldown_remaining_s": max(0, round(cooldown_until - now)),
                    "supports_tools": provider.supports_tools,
                    "supports_streaming": provider.supports_streaming,
                }
            )
        return {"providers": providers}

    @app.get("/api/hooks", dependencies=[Depends(auth_dep)])
    async def get_hooks():
        hm = app.state.hook_manager
        if not hm:
            return {"hooks": []}
        return {"hooks": hm.get_hooks_info()}

    @app.post("/api/hooks/{name}/toggle", dependencies=[Depends(auth_dep)])
    async def toggle_hook(name: str, body: ToggleHookRequest):
        hm = app.state.hook_manager
        if not hm:
            raise HTTPException(status_code=404, detail="Hook manager not available")
        ok = hm.set_enabled(name, body.enabled)
        if not ok:
            raise HTTPException(status_code=404, detail=f"Hook '{name}' not found")
        return {"name": name, "enabled": body.enabled}

    @app.post("/api/hooks/create", dependencies=[Depends(auth_dep)])
    async def create_custom_hook(body: CreateHookRequest):
        """Create a custom hook by saving a .py file to data/custom_hooks/."""
        hm = app.state.hook_manager
        if not hm:
            raise HTTPException(status_code=404, detail="Hook manager not available")

        name = body.name
        event = body.event
        code = body.code

        from core.hooks import HookEvent as HE

        valid_events = {e.value for e in HE}
        if event not in valid_events:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid event '{event}'. Valid: {sorted(valid_events)}",
            )

        # Check name uniqueness
        existing = {h["name"] for h in hm.get_hooks_info()}
        if name in existing:
            raise HTTPException(status_code=409, detail=f"Hook '{name}' already exists")

        # Build full source
        source = f'''"""Custom hook: {name}"""

from core.hooks import BaseHook, HookEvent, HookResult
import logging

logger = logging.getLogger(__name__)


class Hook(BaseHook):
    name = "{name}"
    event = HookEvent.{event.upper()}

{code}
'''
        # Validate syntax and safety
        try:
            tree = compile(
                source, f"{name}.py", "exec", flags=__import__("ast").PyCF_ONLY_AST
            )
        except SyntaxError as e:
            raise HTTPException(status_code=400, detail=f"Syntax error in code: {e}")

        import ast

        _BLOCKED_IMPORTS = {
            "os",
            "subprocess",
            "sys",
            "shutil",
            "pathlib",
            "socket",
            "http",
            "urllib",
            "requests",
            "ctypes",
            "signal",
            "multiprocessing",
            "threading",
            "importlib",
            "builtins",
            "code",
            "codeop",
        }
        _BLOCKED_CALLS = {
            "__import__",
            "eval",
            "exec",
            "compile",
            "open",
            "getattr",
            "setattr",
            "delattr",
            "globals",
            "locals",
            "breakpoint",
            "exit",
            "quit",
        }
        _ALLOWED_IMPORTS = {
            "core.hooks",
            "logging",
            "json",
            "re",
            "datetime",
            "time",
            "math",
            "collections",
            "dataclasses",
            "typing",
            "enum",
            "functools",
            "itertools",
        }

        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                mod = None
                if isinstance(node, ast.Import):
                    mod = node.names[0].name.split(".")[0]
                elif node.module:
                    mod = node.module.split(".")[0]
                if mod and mod in _BLOCKED_IMPORTS:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Blocked import: '{mod}'. Allowed: {sorted(_ALLOWED_IMPORTS)}",
                    )
            elif isinstance(node, ast.Call):
                func_name = ""
                if isinstance(node.func, ast.Name):
                    func_name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    func_name = node.func.attr
                if func_name in _BLOCKED_CALLS:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Blocked function call: '{func_name}'",
                    )

        # Save file
        import os

        hooks_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            "data",
            "custom_hooks",
        )
        os.makedirs(hooks_dir, exist_ok=True)
        filepath = os.path.join(hooks_dir, f"{name}.py")
        with open(filepath, "w", encoding="utf-8") as f:
            f.write(source)

        # Hot-load into running HookManager
        loaded = hm._load_custom_hooks(hooks_dir, {})
        if loaded == 0:
            # Clean up the file if it didn't load
            os.remove(filepath)
            raise HTTPException(
                status_code=400,
                detail="Hook file saved but failed to load. Check logs.",
            )

        return {"name": name, "event": event, "file": filepath, "status": "created"}

    @app.delete("/api/hooks/{name}", dependencies=[Depends(auth_dep)])
    async def delete_custom_hook(name: str):
        """Delete a custom hook file and unregister it."""
        import re

        # Validate name to prevent path traversal (same regex as create)
        if not re.match(r"^[a-z][a-z0-9_]*$", name):
            raise HTTPException(status_code=400, detail="Invalid hook name")

        hm = app.state.hook_manager
        if not hm:
            raise HTTPException(status_code=404, detail="Hook manager not available")

        hooks_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
            "data",
            "custom_hooks",
        )
        filepath = os.path.join(hooks_dir, f"{name}.py")
        if not os.path.isfile(filepath):
            raise HTTPException(
                status_code=404, detail=f"Custom hook file '{name}.py' not found"
            )

        os.remove(filepath)

        # Remove from running HookManager
        from core.hooks import HookEvent as HE

        for event in HE:
            hooks_list = hm._hooks.get(event, [])
            hm._hooks[event] = [h for h in hooks_list if h.name != name]

        return {"name": name, "status": "deleted"}

    @app.get("/api/pipelines", dependencies=[Depends(auth_dep)])
    async def get_pipelines():
        pe = app.state.pipeline_engine
        if not pe:
            return {"pipelines": []}
        return {"pipelines": pe.list_pipelines()}

    @app.get("/api/gamification/projects", dependencies=[Depends(auth_dep)])
    async def gam_projects():
        ge = app.state.gamification_engine
        if not ge:
            return []
        return await ge.get_projects()

    @app.post("/api/gamification/projects", dependencies=[Depends(auth_dep)])
    async def gam_register_project(body: RegisterProjectRequest):
        ge = app.state.gamification_engine
        if not ge:
            raise HTTPException(status_code=503, detail="Gamification not available")
        return await ge.register_project(body.name, body.git_path)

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
                f"Level Up! Теперь {profile['level_name']} (Lv.{profile['level']})"
            )
        if result.get("new_achievements") and app.state.notifier:
            for ach in result["new_achievements"]:
                await app.state.notifier.notify(
                    f"Achievement Unlocked: {ach['icon']} {ach['name']}"
                )
        return result
