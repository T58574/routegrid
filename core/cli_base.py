"""Base class for CLI bridge wrappers (Claude, Codex, Cursor, GitHub).

Extracts common patterns:
- Executable resolution via shutil.which()
- Windows .cmd/.bat wrapper handling
- Async subprocess capture with timeout
- Streaming subprocess output line-by-line
- Environment variable overrides for subprocesses
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
from typing import AsyncGenerator

logger = logging.getLogger(__name__)


def resolve_cmd_prefix(exe_path: str | None) -> list[str]:
    """Build a command prefix list from an executable path.

    On Windows, .cmd/.bat wrappers cannot be executed directly by
    asyncio.create_subprocess_exec — route them through cmd.exe.
    """
    if not exe_path:
        return []
    if os.name == "nt" and exe_path.lower().endswith((".cmd", ".bat")):
        return ["cmd.exe", "/d", "/c", exe_path]
    return [exe_path]


class BaseCliBridge:
    """Shared foundation for CLI bridge classes.

    Subclasses should set `_cli_name` and optionally override
    `_resolve_cmd_prefix()` for tool-specific logic (e.g. Codex node.js entry).
    """

    _cli_name: str = ""  # e.g. "codex", "agent", "gh"

    def __init__(
        self,
        cli_name: str = "",
        working_dir: str = "",
        env_overrides: dict[str, str] | None = None,
    ):
        name = cli_name or self._cli_name
        self._exe: str | None = shutil.which(name) if name else None
        self._cmd_prefix: list[str] = self._resolve_cmd_prefix()
        self._working_dir = str(working_dir or "").strip()
        self._env_overrides = dict(env_overrides or {})

    def _resolve_cmd_prefix(self) -> list[str]:
        """Default prefix resolution. Override for custom logic."""
        return resolve_cmd_prefix(self._exe)

    @property
    def is_available(self) -> bool:
        return bool(self._cmd_prefix)

    def _build_env(self) -> dict[str, str]:
        """Build subprocess environment with overrides applied.

        Always returns a full env dict (never None) to ensure CLAUDECODE
        is removed — prevents "nested session" block in Claude CLI v2.1+.
        """
        env = dict(os.environ)
        if self._env_overrides:
            env.update(self._env_overrides)
        # Remove CLAUDECODE to prevent nested-session detection
        # when NEXUS spawns CLI subprocesses from within a Claude Code session
        env.pop("CLAUDECODE", None)
        return env

    async def test_connection(self, *args: str) -> dict:
        """Run a version/status check command. Returns {ok, version|error}."""
        if not self.is_available:
            return {
                "ok": False,
                "error": f"{self._cli_name or 'CLI'} not found in PATH",
            }
        try:
            cmd_args = list(args) if args else ["--version"]
            proc = await asyncio.create_subprocess_exec(
                *self._cmd_prefix,
                *cmd_args,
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

    async def _run_capture(
        self, args: list[str], *, timeout_s: float = 30.0
    ) -> tuple[int, str]:
        """Run a CLI command and capture stdout+stderr. Returns (returncode, text)."""
        proc = await asyncio.create_subprocess_exec(
            *self._cmd_prefix,
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            cwd=(self._working_dir or None),
            env=self._build_env(),
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout_s)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
            raise
        text = (out or b"").decode("utf-8", errors="replace").strip()
        return int(proc.returncode or 0), text

    async def _run_stream_lines(
        self,
        args: list[str],
        *,
        timeout_s: float = 120.0,
        stdin_data: str = "",
    ) -> AsyncGenerator[str, None]:
        """Run a CLI command and yield stdout lines as they arrive.

        Used for streaming CLI output (e.g. --output-format stream-json).
        Yields each line (stripped) as it becomes available.
        If stdin_data is provided, it's written to the subprocess stdin.
        """
        proc = await asyncio.create_subprocess_exec(
            *self._cmd_prefix,
            *args,
            stdin=asyncio.subprocess.PIPE if stdin_data else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=(self._working_dir or None),
            env=self._build_env(),
            limit=4
            * 1024
            * 1024,  # 4 MB — Claude stream-json lines can exceed default 64 KB
        )

        # Feed stdin if provided, then close
        if stdin_data and proc.stdin:
            try:
                proc.stdin.write(stdin_data.encode("utf-8"))
                await proc.stdin.drain()
                proc.stdin.close()
            except Exception:
                pass

        yielded = False
        try:
            if proc.stdout is not None:
                deadline = asyncio.get_running_loop().time() + timeout_s
                while True:
                    remaining = deadline - asyncio.get_running_loop().time()
                    if remaining <= 0:
                        break
                    try:
                        line = await asyncio.wait_for(
                            proc.stdout.readline(), timeout=min(remaining, 30.0)
                        )
                    except asyncio.TimeoutError:
                        continue
                    if not line:
                        break
                    text = line.decode("utf-8", errors="replace").strip()
                    if text:
                        yielded = True
                        yield text
        finally:
            # Read stderr for diagnostics
            stderr_text = ""
            if proc.stderr:
                try:
                    raw = await asyncio.wait_for(proc.stderr.read(), timeout=5.0)
                    stderr_text = (raw or b"").decode("utf-8", errors="replace").strip()
                except Exception:
                    pass
            try:
                proc.kill()
            except Exception:
                pass
            try:
                await proc.wait()
            except Exception:
                pass
            rc = proc.returncode
            if stderr_text:
                logger.warning(
                    "%s stderr (rc=%s): %s",
                    self._cli_name or "CLI",
                    rc,
                    stderr_text[:2000],
                )
            if not yielded and rc and rc != 0:
                logger.error(
                    "%s exited with code %s and no output. stderr: %s",
                    self._cli_name or "CLI",
                    rc,
                    stderr_text[:500] or "(empty)",
                )
