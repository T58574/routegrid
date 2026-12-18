"""Macro CRUD API — create, update, delete, execute macros."""

import asyncio
import json
import subprocess
import uuid
import webbrowser
from datetime import datetime

from fastapi import Depends, HTTPException
from starlette.requests import Request

from interfaces.api.models import CreateMacroRequest, PatchMacroRequest
from memory.db import get_connection


def register_macro_routes(app, auth_dep):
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
        body = CreateMacroRequest(**(await request.json()))
        macro_id = str(uuid.uuid4())[:8]
        name = body.name
        trigger = body.trigger_phrase
        actions = body.actions
        active = 1 if body.active else 0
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
        body = PatchMacroRequest(**(await request.json()))
        db = await get_connection()
        try:
            cursor = await db.execute("SELECT id FROM macros WHERE id = ?", (macro_id,))
            if not await cursor.fetchone():
                raise HTTPException(status_code=404, detail="Macro not found")
            fields = []
            values = []
            if body.name is not None:
                fields.append("name = ?")
                values.append(body.name)
            if body.trigger_phrase is not None:
                fields.append("trigger_phrase = ?")
                values.append(body.trigger_phrase)
            if body.active is not None:
                fields.append("active = ?")
                values.append(1 if body.active else 0)
            if body.actions is not None:
                fields.append("actions = ?")
                values.append(json.dumps(body.actions))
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
                    if param and app.state.orchestrator:
                        resp = await app.state.orchestrator.process_message(param)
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
                                import shlex

                                cmd_argv = shlex.split(app_info.launch_cmd)
                                await asyncio.to_thread(subprocess.Popen, cmd_argv)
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
                    if app.state.notifier and param:
                        await app.state.notifier.send_web_only(param)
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
