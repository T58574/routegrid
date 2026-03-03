"""
Codex CLI bridge for non-interactive calls from NEXUS.

Uses `codex exec --json` and captures the final assistant message with
`--output-last-message`.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import tempfile
import time
from typing import AsyncGenerator

logger = logging.getLogger(__name__)


class CodexBridge:
    """Thin async wrapper around codex CLI."""

    def __init__(
        self,
        model: str = "",
        sandbox: str = "workspace-write",
        approval: str = "never",
        working_dir: str = "",
        skip_git_repo_check: bool = True,
    ):
        self._model = model.strip()
        self._sandbox = sandbox.strip() or "workspace-write"
        self._approval = approval.strip() or "never"
        self._working_dir = working_dir.strip()
        self._skip_git_repo_check = bool(skip_git_repo_check)
        # Cache the full path — on Windows npm installs .cmd wrappers
        # that asyncio.create_subprocess_exec cannot resolve by bare name.
        self._exe: str | None = shutil.which("codex")
        self._cmd_prefix: list[str] = self._resolve_cmd_prefix()
        self._models_cache: list[dict] = []
        self._models_cache_ts: float = 0.0

    def _resolve_cmd_prefix(self) -> list[str]:
        if not self._exe:
            return []

        if os.name == "nt" and self._exe.lower().endswith(".cmd"):
            wrapper_dir = os.path.dirname(self._exe)
            js_entry = os.path.join(
                wrapper_dir, "node_modules", "@openai", "codex", "bin", "codex.js"
            )
            if os.path.isfile(js_entry):
                local_node = os.path.join(wrapper_dir, "node.exe")
                node_bin = (
                    local_node if os.path.isfile(local_node) else shutil.which("node")
                )
                if node_bin:
                    return [node_bin, js_entry]
            return ["cmd.exe", "/d", "/c", self._exe]

        return [self._exe]

    @property
    def is_available(self) -> bool:
        return bool(self._cmd_prefix)

    async def test_connection(self) -> dict:
        if not self.is_available:
            return {"ok": False, "error": "codex CLI not found in PATH"}
        try:
            proc = await asyncio.create_subprocess_exec(
                *self._cmd_prefix,
                "--version",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            out, _ = await proc.communicate()
            text = (out or b"").decode("utf-8", errors="replace").strip()
            if proc.returncode != 0:
                return {"ok": False, "error": text or f"exit code {proc.returncode}"}
            return {"ok": True, "version": text}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def list_models(self, include_hidden: bool = False) -> dict:
        """Fetch currently available models from codex app-server."""
        if not self.is_available:
            return {"ok": False, "error": "codex CLI not found in PATH", "models": []}

        now = time.monotonic()
        if (
            not include_hidden
            and self._models_cache
            and (now - self._models_cache_ts) < 30.0
        ):
            return {"ok": True, "models": list(self._models_cache)}

        proc: asyncio.subprocess.Process | None = None
        stderr_task: asyncio.Task | None = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *self._cmd_prefix,
                "app-server",
                "--listen",
                "stdio://",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            async def _drain_stderr() -> None:
                if proc is None or proc.stderr is None:
                    return
                while True:
                    line = await proc.stderr.readline()
                    if not line:
                        break

            async def _send(payload: dict) -> None:
                if proc is None or proc.stdin is None:
                    raise RuntimeError("codex app-server stdin is not available")
                wire = json.dumps(payload, separators=(",", ":")) + "\n"
                proc.stdin.write(wire.encode("utf-8"))
                await proc.stdin.drain()

            async def _wait_for_response(
                request_id: str, timeout_s: float = 12.0
            ) -> dict:
                if proc is None or proc.stdout is None:
                    raise RuntimeError("codex app-server stdout is not available")

                deadline = asyncio.get_running_loop().time() + timeout_s
                while True:
                    remaining = deadline - asyncio.get_running_loop().time()
                    if remaining <= 0:
                        raise TimeoutError(
                            f"Timed out waiting for app-server response: {request_id}"
                        )
                    line = await asyncio.wait_for(
                        proc.stdout.readline(), timeout=remaining
                    )
                    if not line:
                        raise RuntimeError(
                            "codex app-server exited before returning a response"
                        )
                    text_line = line.decode("utf-8", errors="replace").strip()
                    if not text_line:
                        continue
                    try:
                        payload = json.loads(text_line)
                    except Exception:
                        continue
                    if str(payload.get("id", "")) != request_id:
                        continue
                    if "error" in payload:
                        err = payload.get("error")
                        msg = ""
                        if isinstance(err, dict):
                            msg = str(err.get("message", "")).strip()
                        if not msg:
                            msg = str(err or "").strip()
                        raise RuntimeError(msg or "app-server returned an error")
                    return payload

            stderr_task = asyncio.create_task(_drain_stderr())

            init_id = "nexus-init"
            await _send(
                {
                    "id": init_id,
                    "method": "initialize",
                    "params": {
                        "clientInfo": {"name": "nexus-web", "version": "1.0"},
                        "capabilities": {"experimentalApi": True},
                    },
                }
            )
            await _wait_for_response(init_id)
            await _send({"method": "initialized"})

            models: list[dict] = []
            seen_ids: set[str] = set()
            seen_cursors: set[str] = set()
            cursor: str | None = None
            page = 0

            while True:
                req_id = f"nexus-models-{page}"
                params: dict = {"limit": 100, "includeHidden": bool(include_hidden)}
                if cursor:
                    params["cursor"] = cursor

                await _send({"id": req_id, "method": "model/list", "params": params})
                response = await _wait_for_response(req_id)
                result = response.get("result", {})
                if not isinstance(result, dict):
                    raise RuntimeError("Invalid model/list response format")

                data = result.get("data", [])
                if isinstance(data, list):
                    for item in data:
                        if not isinstance(item, dict):
                            continue
                        model_id = str(item.get("model") or item.get("id") or "").strip()
                        if not model_id or model_id in seen_ids:
                            continue
                        seen_ids.add(model_id)
                        models.append(
                            {
                                "id": model_id,
                                "label": str(item.get("displayName") or model_id),
                                "is_default": bool(item.get("isDefault")),
                            }
                        )

                next_cursor = result.get("nextCursor")
                if next_cursor is None:
                    break
                cursor = str(next_cursor).strip()
                if not cursor or cursor in seen_cursors:
                    break
                seen_cursors.add(cursor)
                page += 1
                if page >= 20:
                    break

            if not include_hidden:
                self._models_cache = list(models)
                self._models_cache_ts = time.monotonic()
            return {"ok": True, "models": models}
        except Exception as e:
            return {"ok": False, "error": str(e), "models": []}
        finally:
            if proc is not None:
                try:
                    if proc.stdin is not None:
                        proc.stdin.close()
                except Exception:
                    pass
                try:
                    await asyncio.wait_for(proc.wait(), timeout=1.0)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    try:
                        await proc.wait()
                    except Exception:
                        pass
            if stderr_task is not None:
                try:
                    await asyncio.wait_for(stderr_task, timeout=0.5)
                except Exception:
                    stderr_task.cancel()

    async def stream_response(self, message: str) -> AsyncGenerator[dict, None]:
        """
        Yield websocket-friendly events:
        - {"type":"chunk","data":"..."}
        - {"type":"tool","name":"codex_event"}
        - {"type":"error","message":"..."}
        - {"type":"done", ...}
        """
        if not self.is_available:
            yield {"type": "error", "message": "codex CLI not found in PATH"}
            return

        tmp_fd, tmp_path = tempfile.mkstemp(prefix="nexus_codex_", suffix=".txt")
        os.close(tmp_fd)
        try:
            cmd: list[str] = [
                *self._cmd_prefix,
                "exec",
                "--json",
                "--sandbox",
                self._sandbox,
                "--output-last-message",
                tmp_path,
            ]
            # `codex exec` does not support --ask-for-approval;
            # use --full-auto for automatic approval with sandboxing.
            if self._approval in ("never", "on-request"):
                cmd.append("--full-auto")
            if self._skip_git_repo_check:
                cmd.append("--skip-git-repo-check")
            if self._model:
                cmd.extend(["--model", self._model])
            if self._working_dir:
                cmd.extend(["--cd", self._working_dir])
            cmd.append(message)

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )

            raw_lines: list[str] = []
            if proc.stdout is not None:
                while True:
                    line = await proc.stdout.readline()
                    if not line:
                        break
                    text_line = line.decode("utf-8", errors="replace").strip()
                    if not text_line:
                        continue

                    try:
                        event = json.loads(text_line)
                    except Exception:
                        raw_lines.append(text_line)
                        continue

                    event_type = str(event.get("type", ""))
                    if event_type == "error":
                        msg = str(event.get("message", "")).strip()
                        if msg:
                            yield {"type": "chunk", "data": f"[codex] {msg}\n"}
                    elif event_type == "item.completed":
                        yield {"type": "tool", "name": "codex_item_completed"}
                    elif event_type == "turn.failed":
                        err = event.get("error") or {}
                        msg = str(err.get("message", "")).strip()
                        if msg:
                            yield {"type": "error", "message": msg}

            returncode = await proc.wait()

            output_text = ""
            try:
                with open(tmp_path, encoding="utf-8") as f:
                    output_text = f.read().strip()
            except Exception:
                output_text = ""

            if not output_text and raw_lines:
                output_text = "\n".join(raw_lines).strip()

            if output_text:
                yield {"type": "chunk", "data": output_text}

            if returncode != 0 and not output_text:
                yield {
                    "type": "error",
                    "message": f"codex exited with code {returncode}",
                }
                return

            # Report the model that was actually used (from --model flag
            # or "default" when Codex uses its built-in default)
            resolved_model = self._model or "codex-default"
            yield {
                "type": "done",
                "provider": "codex-cli",
                "model": resolved_model,
                "total_tokens": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "context_pct": 0,
            }
        except Exception as e:
            logger.error("CodexBridge stream failed: %s", e, exc_info=True)
            yield {"type": "error", "message": f"Codex error: {e}"}
        finally:
            try:
                os.remove(tmp_path)
            except Exception:
                pass
