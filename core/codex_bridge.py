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

    @property
    def is_available(self) -> bool:
        return self._exe is not None

    async def test_connection(self) -> dict:
        if not self.is_available:
            return {"ok": False, "error": "codex CLI not found in PATH"}
        try:
            proc = await asyncio.create_subprocess_exec(
                self._exe,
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
                self._exe,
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

            yield {
                "type": "done",
                "provider": "codex-cli",
                "model": self._model or "default",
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
