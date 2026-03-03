import asyncio
import json
import os
import subprocess

from fastapi import Depends, HTTPException, Query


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
    async def set_workspace(body: dict):
        path = (body.get("path") or "").strip()
        if not path:
            raise HTTPException(status_code=400, detail="'path' required")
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
    async def git_check_and_push(body: dict | None = None):
        message = str((body or {}).get("message", "")).strip()
        if len(message) > 200:
            raise HTTPException(status_code=400, detail="Commit message is too long")

        if git_push_lock.locked():
            raise HTTPException(
                status_code=409,
                detail="Git check/push is already running. Wait for it to finish.",
            )

        project_root = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
        script_path = os.path.join(project_root, "scripts", "check-and-push.ps1")
        if not os.path.isfile(script_path):
            raise HTTPException(status_code=500, detail="check-and-push script not found")

        cmd = ["powershell", "-ExecutionPolicy", "Bypass", "-File", script_path, "-Json"]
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
                f"Level Up! Теперь {profile['level_name']} (Lv.{profile['level']})"
            )
        if result.get("new_achievements") and app.state.notifier:
            for ach in result["new_achievements"]:
                await app.state.notifier.notify(
                    f"Achievement Unlocked: {ach['icon']} {ach['name']}"
                )
        return result
