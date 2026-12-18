"""
Cursor CLI bridge for non-interactive calls from NEXUS.

Intended usage (Cursor CLI "agent" command in print/non-interactive mode):
  agent -p "find and fix performance issues" --model "gpt-5.2" --print

The CLI surface may vary by Cursor version. This bridge is defensive:
- `--print` is optional and auto-retried without it if unsupported
- model listing is best-effort (tries several common commands)

Enhanced features:
- Working directory support via BaseCliBridge
- Environment variable overrides
- Streaming line-by-line output
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import AsyncGenerator

from core.cli_base import BaseCliBridge

logger = logging.getLogger(__name__)


class CursorBridge(BaseCliBridge):
    """Enhanced async wrapper around Cursor CLI `agent` command."""

    def __init__(
        self,
        model: str = "",
        cmd: str = "agent",
        print_mode: bool = True,
        working_dir: str = "",
        *,
        env_overrides: dict[str, str] | None = None,
        timeout_s: float = 120.0,
    ):
        self._model = str(model or "").strip()
        self._cmd_name = str(cmd or "agent").strip() or "agent"
        self._print_mode = bool(print_mode)
        self._timeout_s = float(timeout_s) if timeout_s > 0 else 120.0
        super().__init__(
            cli_name=self._cmd_name,
            working_dir=working_dir,
            env_overrides=env_overrides,
        )

        self._models_cache: list[dict] = []
        self._models_cache_ts: float = 0.0

    async def test_connection(self) -> dict:
        if not self.is_available:
            return {"ok": False, "error": f"{self._cmd_name} CLI not found in PATH"}

        async def _try(args: list[str]) -> tuple[bool, str]:
            proc = await asyncio.create_subprocess_exec(
                *self._cmd_prefix,
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=self._build_env(),
            )
            out, _ = await proc.communicate()
            text = (out or b"").decode("utf-8", errors="replace").strip()
            return (proc.returncode == 0, text)

        try:
            ok, text = await _try(["--version"])
            if not ok:
                ok, text = await _try(["-V"])
            if not ok:
                return {"ok": False, "error": text or "failed to execute CLI"}
            return {"ok": True, "version": text}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    @staticmethod
    def _parse_models_from_text(text: str) -> list[dict]:
        raw = str(text or "").strip()
        if not raw:
            return []

        # JSON payloads: list OR {models:[...]} OR {data:[...]}
        try:
            parsed = json.loads(raw)
            payload = parsed
            if isinstance(parsed, dict):
                payload = parsed.get("models") or parsed.get("data") or []
            if isinstance(payload, list):
                out: list[dict] = []
                seen: set[str] = set()
                for item in payload:
                    if isinstance(item, str):
                        mid = item.strip()
                        if not mid or mid in seen:
                            continue
                        seen.add(mid)
                        out.append({"id": mid, "label": mid, "is_default": False})
                        continue
                    if not isinstance(item, dict):
                        continue
                    mid = str(item.get("id") or item.get("model") or "").strip()
                    if not mid or mid in seen:
                        continue
                    seen.add(mid)
                    out.append(
                        {
                            "id": mid,
                            "label": str(
                                item.get("label") or item.get("displayName") or mid
                            ),
                            "is_default": bool(
                                item.get("is_default") or item.get("isDefault")
                            ),
                        }
                    )
                return out
        except Exception:
            pass

        # Plain-text: one model id per line; tolerate bullets.
        out: list[dict] = []
        seen: set[str] = set()
        for line in raw.splitlines():
            s = line.strip()
            if not s:
                continue
            s = re.sub(r"^[\-\*\u2022]\s*", "", s).strip()
            s = s.split(" ", 1)[0].strip()
            if not s:
                continue
            if s in seen:
                continue
            seen.add(s)
            out.append({"id": s, "label": s, "is_default": False})
        return out

    async def list_models(self) -> dict:
        if not self.is_available:
            return {
                "ok": False,
                "error": f"{self._cmd_name} CLI not found in PATH",
                "models": [],
            }

        now = time.monotonic()
        if self._models_cache and (now - self._models_cache_ts) < 30.0:
            return {"ok": True, "models": list(self._models_cache)}

        candidates: list[list[str]] = [
            ["--list-models", "--json"],
            ["--list-models"],
            ["models", "--json"],
            ["models"],
            ["model", "list", "--json"],
            ["model", "list"],
        ]

        last_error = ""
        for args in candidates:
            try:
                code, text = await self._run_capture(args, timeout_s=12.0)
                models = self._parse_models_from_text(text)
                if code == 0 and models:
                    self._models_cache = list(models)
                    self._models_cache_ts = time.monotonic()
                    return {"ok": True, "models": models}
                if code != 0 and text:
                    last_error = text
            except Exception as e:
                last_error = str(e)

        if last_error:
            return {"ok": False, "error": last_error, "models": []}
        return {"ok": False, "error": "Cursor CLI did not report models", "models": []}

    async def stream_response(self, message: str) -> AsyncGenerator[dict, None]:
        """
        Yield websocket-friendly events:
        - {"type":"chunk","data":"..."}
        - {"type":"error","message":"..."}
        - {"type":"done", ...}
        """
        if not self.is_available:
            yield {
                "type": "error",
                "message": f"{self._cmd_name} CLI not found in PATH",
            }
            return

        async def _run_once(with_print: bool) -> tuple[int, str]:
            cmd: list[str] = [*self._cmd_prefix, "-p", str(message or "")]
            if self._model:
                cmd.extend(["--model", self._model])
            if with_print:
                cmd.append("--print")

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                cwd=(self._working_dir or None),
                env=self._build_env(),
            )
            try:
                out, _ = await asyncio.wait_for(
                    proc.communicate(), timeout=self._timeout_s
                )
            except asyncio.TimeoutError:
                try:
                    proc.kill()
                except Exception:
                    pass
                return 1, f"{self._cmd_name} timed out after {self._timeout_s}s"
            text = (out or b"").decode("utf-8", errors="replace").strip()
            return int(proc.returncode or 0), text

        try:
            code, text = await _run_once(self._print_mode)
            if code != 0 and self._print_mode:
                lowered = text.lower()
                if ("--print" in lowered) and (
                    "unknown option" in lowered
                    or "unknown flag" in lowered
                    or "unrecognized option" in lowered
                    or "invalid option" in lowered
                ):
                    code, text = await _run_once(False)

            if text:
                yield {"type": "chunk", "data": text}
            if code != 0:
                yield {
                    "type": "error",
                    "message": text or f"{self._cmd_name} exited with code {code}",
                }
                return

            resolved_model = self._model or "cursor-default"
            yield {
                "type": "done",
                "provider": "cursor-cli",
                "model": resolved_model,
                "total_tokens": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "context_pct": 0,
            }
        except Exception as e:
            logger.error("CursorBridge stream failed: %s", e, exc_info=True)
            yield {"type": "error", "message": f"Cursor error: {e}"}
