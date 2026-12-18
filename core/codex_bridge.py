"""
Codex CLI bridge for non-interactive calls from NEXUS.

Uses `codex exec --json` with enhanced flags:
  --full-auto              — automatic approval + workspace write
  --output-last-message    — capture final response to file
  --output-schema          — validated JSON output via schema
  --cd                     — set working directory
  --add-dir                — grant additional directory access
  --search                 — enable web search
  -c reasoning_effort=X    — control reasoning depth
  --profile                — named configuration profiles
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
    """Enhanced async wrapper around Codex CLI."""

    def __init__(
        self,
        model: str = "",
        sandbox: str = "workspace-write",
        approval: str = "never",
        working_dir: str = "",
        skip_git_repo_check: bool = True,
        *,
        # New enhanced parameters
        full_auto: bool = True,
        reasoning_effort: str = "",
        output_schema: str = "",
        profile: str = "",
        add_dirs: list[str] | None = None,
        web_search: bool = False,
        env_overrides: dict[str, str] | None = None,
        config_overrides: dict[str, str] | None = None,
    ):
        self._model = model.strip()
        self._sandbox = sandbox.strip() or "workspace-write"
        self._approval = approval.strip() or "never"
        self._working_dir = working_dir.strip()
        self._skip_git_repo_check = bool(skip_git_repo_check)
        self._full_auto = bool(full_auto)
        self._reasoning_effort = reasoning_effort.strip() if reasoning_effort else ""
        self._output_schema = output_schema.strip() if output_schema else ""
        self._profile = profile.strip() if profile else ""
        self._add_dirs = add_dirs or []
        self._web_search = bool(web_search)
        self._env_overrides = dict(env_overrides or {})
        self._config_overrides = dict(config_overrides or {})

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

    def _build_env(self) -> dict[str, str] | None:
        """Build subprocess environment with overrides."""
        if not self._env_overrides:
            return None
        env = dict(os.environ)
        env.update(self._env_overrides)
        return env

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
                env=self._build_env(),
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
                env=self._build_env(),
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
                        model_id = str(
                            item.get("model") or item.get("id") or ""
                        ).strip()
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

    def _build_exec_args(self, message: str, tmp_path: str) -> list[str]:
        """Build the full codex exec argument list."""
        cmd: list[str] = [
            *self._cmd_prefix,
            "exec",
        ]

        # JSONL streaming output
        cmd.append("--json")

        # Sandbox mode
        cmd.extend(["--sandbox", self._sandbox])

        # Output last message to file
        cmd.extend(["--output-last-message", tmp_path])

        # Full auto mode (approval + workspace write, no prompts)
        if self._full_auto:
            cmd.append("--full-auto")

        # Skip git repo check
        if self._skip_git_repo_check:
            cmd.append("--skip-git-repo-check")

        # Model selection
        if self._model:
            cmd.extend(["--model", self._model])

        # Working directory
        if self._working_dir:
            cmd.extend(["--cd", self._working_dir])

        # Additional writable directories
        for d in self._add_dirs:
            if d.strip():
                cmd.extend(["--add-dir", d.strip()])

        # Web search
        if self._web_search:
            cmd.append("--search")

        # Profile
        if self._profile:
            cmd.extend(["--profile", self._profile])

        # Output schema for structured responses
        if self._output_schema and os.path.isfile(self._output_schema):
            cmd.extend(["--output-schema", self._output_schema])

        # Config overrides (key=value pairs)
        if self._reasoning_effort:
            cmd.extend(["-c", f"model_reasoning_effort={self._reasoning_effort}"])
        for key, value in self._config_overrides.items():
            cmd.extend(["-c", f"{key}={value}"])

        # The actual prompt
        cmd.append(message)

        return cmd

    # ── Helpers for item content extraction ──────────────────────────

    @staticmethod
    def _extract_item_text(item: dict) -> str:
        """Extract text content from a Codex item (message, reasoning, etc.).

        Handles multiple possible content formats from the Responses API:
        - content: [{"type": "output_text", "text": "..."}]
        - content: [{"type": "text", "text": "..."}]
        - content: "plain string"
        - summary: [{"type": "summary_text", "text": "..."}]
        """
        parts: list[str] = []

        for key in ("content", "summary"):
            block = item.get(key)
            if isinstance(block, str) and block.strip():
                parts.append(block.strip())
            elif isinstance(block, list):
                for entry in block:
                    if isinstance(entry, dict):
                        text = str(entry.get("text", "")).strip()
                        if text:
                            parts.append(text)
                    elif isinstance(entry, str) and entry.strip():
                        parts.append(entry.strip())

        return "\n\n".join(parts)

    @staticmethod
    async def _iter_stream_lines(
        reader: asyncio.StreamReader,
        *,
        chunk_size: int = 16384,
        max_buffer_bytes: int = 8 * 1024 * 1024,
    ) -> AsyncGenerator[bytes, None]:
        """Yield newline-delimited records without the 64 KiB readline limit."""
        buffer = bytearray()

        while True:
            chunk = await reader.read(chunk_size)
            if not chunk:
                break

            buffer.extend(chunk)
            while True:
                newline_at = buffer.find(b"\n")
                if newline_at < 0:
                    break
                line = bytes(buffer[: newline_at + 1])
                del buffer[: newline_at + 1]
                yield line

            if len(buffer) > max_buffer_bytes:
                raise ValueError(
                    "Codex emitted a JSON event larger than "
                    f"{max_buffer_bytes} bytes without a newline separator"
                )

        if buffer:
            yield bytes(buffer)

    async def stream_response(self, message: str) -> AsyncGenerator[dict, None]:
        """
        Yield websocket-friendly events:
        - {"type":"chunk","data":"..."}        — streamed text / reasoning
        - {"type":"tool","name":"tool_info"}   — tool usage
        - {"type":"error","message":"..."}     — errors
        - {"type":"done", ...}                 — completion
        """
        if not self.is_available:
            yield {"type": "error", "message": "codex CLI not found in PATH"}
            return

        tmp_fd, tmp_path = tempfile.mkstemp(prefix="nexus_codex_", suffix=".txt")
        os.close(tmp_fd)
        streamed_any_text = False
        try:
            cmd = self._build_exec_args(message, tmp_path)

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=self._build_env(),
            )

            raw_lines: list[str] = []
            in_reasoning = False  # Track if we're inside a <thinking> block

            if proc.stdout is not None:
                async for line in self._iter_stream_lines(proc.stdout):
                    text_line = line.decode("utf-8", errors="replace").strip()
                    if not text_line:
                        continue

                    try:
                        event = json.loads(text_line)
                    except Exception:
                        raw_lines.append(text_line)
                        continue

                    event_type = str(event.get("type", ""))

                    # ── Error events ──
                    if event_type == "error":
                        msg = str(event.get("message", "")).strip()
                        if msg:
                            yield {"type": "chunk", "data": f"[codex] {msg}\n"}

                    # ── Item lifecycle ──
                    elif event_type == "item.started":
                        item = event.get("item", {})
                        item_type = item.get("type", "")
                        if item_type == "reasoning" and not in_reasoning:
                            in_reasoning = True
                            yield {"type": "chunk", "data": "<thinking>"}
                            streamed_any_text = True

                    elif event_type == "item.completed":
                        item = event.get("item", {})
                        item_type = item.get("type", "")

                        if item_type == "function_call":
                            name = item.get("name", "codex_tool")
                            yield {"type": "tool", "name": name}

                        elif item_type == "file_edit":
                            fname = item.get("filename", "file")
                            yield {"type": "tool", "name": f"edit:{fname}"}

                        elif item_type in ("command", "command_execution"):
                            cmd_text = str(item.get("command", "exec"))[:40]
                            yield {"type": "tool", "name": f"cmd:{cmd_text}"}

                        elif item_type == "message":
                            # Close any open thinking block before message
                            if in_reasoning:
                                yield {"type": "chunk", "data": "</thinking>\n\n"}
                                in_reasoning = False
                            text = self._extract_item_text(item)
                            if text:
                                yield {"type": "chunk", "data": text}
                                streamed_any_text = True

                        elif item_type == "reasoning":
                            text = self._extract_item_text(item)
                            if text:
                                if not in_reasoning:
                                    yield {"type": "chunk", "data": "<thinking>"}
                                yield {"type": "chunk", "data": text}
                                yield {"type": "chunk", "data": "</thinking>\n\n"}
                                in_reasoning = False
                                streamed_any_text = True
                            elif in_reasoning:
                                yield {"type": "chunk", "data": "</thinking>\n\n"}
                                in_reasoning = False
                        else:
                            # Unknown item type — log but don't pollute UI
                            logger.debug(
                                "Codex unknown item.completed type=%s", item_type
                            )

                    # ── Streaming text deltas (if Codex emits them) ──
                    elif event_type in (
                        "response.output_text.delta",
                        "content_part.delta",
                    ):
                        delta = str(event.get("delta", ""))
                        if delta:
                            if in_reasoning:
                                yield {"type": "chunk", "data": "</thinking>\n\n"}
                                in_reasoning = False
                            yield {"type": "chunk", "data": delta}
                            streamed_any_text = True

                    elif event_type == "response.reasoning.delta":
                        delta = str(event.get("delta", ""))
                        if delta:
                            if not in_reasoning:
                                yield {"type": "chunk", "data": "<thinking>"}
                                in_reasoning = True
                            yield {"type": "chunk", "data": delta}
                            streamed_any_text = True

                    elif event_type == "turn.completed":
                        # Close any dangling thinking block
                        if in_reasoning:
                            yield {"type": "chunk", "data": "</thinking>\n\n"}
                            in_reasoning = False

                    elif event_type == "turn.failed":
                        if in_reasoning:
                            yield {"type": "chunk", "data": "</thinking>\n\n"}
                            in_reasoning = False
                        err = event.get("error") or {}
                        msg = str(err.get("message", "")).strip()
                        if msg:
                            yield {"type": "error", "message": msg}

            # Close dangling thinking block if process ended mid-reasoning
            if in_reasoning:
                yield {"type": "chunk", "data": "</thinking>\n\n"}

            returncode = await proc.wait()

            # Fallback: read output-last-message file if nothing was streamed
            output_text = ""
            try:
                with open(tmp_path, encoding="utf-8") as f:
                    output_text = f.read().strip()
            except Exception:
                output_text = ""

            if not streamed_any_text:
                if not output_text and raw_lines:
                    output_text = "\n".join(raw_lines).strip()
                if output_text:
                    yield {"type": "chunk", "data": output_text}

            if returncode != 0 and not output_text and not streamed_any_text:
                yield {
                    "type": "error",
                    "message": f"codex exited with code {returncode}",
                }
                return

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
