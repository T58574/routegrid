"""
GitHub Copilot CLI bridge for non-interactive calls from NEXUS.

Uses `copilot -p "prompt"` with flags:
  -s / --silent       — clean output (no usage stats)
  --allow-all         — auto-approve all permissions
  --autopilot         — autonomous task continuation
  --model MODEL       — model selection
  --allow-tool TOOLS  — tool whitelist
  --deny-tool TOOLS   — tool denylist
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import AsyncGenerator

from core.cli_base import BaseCliBridge

logger = logging.getLogger(__name__)


class CopilotBridge(BaseCliBridge):
    """Async wrapper around GitHub Copilot CLI."""

    _cli_name = "copilot"

    def __init__(
        self,
        model: str = "",
        system_prompt: str = "",
        *,
        autopilot: bool = True,
        allow_all: bool = True,
        silent: bool = True,
        allowed_tools: list[str] | None = None,
        denied_tools: list[str] | None = None,
        working_dir: str = "",
        env_overrides: dict[str, str] | None = None,
        timeout_s: float = 300.0,
    ):
        super().__init__(
            cli_name="copilot",
            working_dir=working_dir,
            env_overrides=env_overrides,
        )
        self._model = str(model or "").strip()
        self._system_prompt = str(system_prompt or "").strip()
        self._autopilot = bool(autopilot)
        self._allow_all = bool(allow_all)
        self._silent = bool(silent)
        self._allowed_tools = allowed_tools or []
        self._denied_tools = denied_tools or []
        self._timeout_s = float(timeout_s) if timeout_s > 0 else 300.0

    def _build_cli_args(self, message: str) -> list[str]:
        """Build argument list for copilot -p."""
        args: list[str] = ["-p", message]

        if self._silent:
            args.append("-s")

        if self._allow_all:
            args.append("--allow-all")

        if self._autopilot:
            args.append("--autopilot")

        if self._model:
            args.extend(["--model", self._model])

        if self._allowed_tools:
            args.append("--allow-tool")
            args.extend(self._allowed_tools)

        if self._denied_tools:
            args.append("--deny-tool")
            args.extend(self._denied_tools)

        return args

    async def stream_response(self, message: str) -> AsyncGenerator[dict, None]:
        """
        Yield websocket-friendly events:
        - {"type":"chunk","data":"..."}
        - {"type":"tool","name":"..."}
        - {"type":"error","message":"..."}
        - {"type":"done", ...}
        """
        if not self.is_available:
            yield {"type": "error", "message": "copilot CLI not found in PATH"}
            return

        # Prepend system prompt if set
        prompt = message
        if self._system_prompt:
            prompt = f"{self._system_prompt}\n\n{message}"

        args = self._build_cli_args(prompt)
        streamed_any = False

        try:
            async for line in self._run_stream_lines(args, timeout_s=self._timeout_s):
                streamed_any = True
                # Try to detect tool usage patterns in copilot output
                # Copilot may output lines like "Running: command..." or file paths
                lower = line.lower()
                if (
                    lower.startswith("running:")
                    or lower.startswith("executing:")
                    or lower.startswith("tool:")
                ):
                    yield {"type": "tool", "name": line.split(":", 1)[-1].strip()[:60]}
                elif lower.startswith("error:") or lower.startswith("[error]"):
                    yield {"type": "chunk", "data": line + "\n"}
                else:
                    yield {"type": "chunk", "data": line + "\n"}

            if not streamed_any:
                # Fallback: try capture mode
                code, text = await self._run_capture(args, timeout_s=self._timeout_s)
                if text:
                    yield {"type": "chunk", "data": text}
                if code != 0 and not text:
                    yield {
                        "type": "error",
                        "message": f"copilot exited with code {code}",
                    }
                    return

            yield {
                "type": "done",
                "provider": "copilot-cli",
                "model": self._model or "copilot-default",
                "total_tokens": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "context_pct": 0,
            }
        except Exception as e:
            logger.error("CopilotBridge stream failed: %s", e, exc_info=True)
            yield {"type": "error", "message": f"Copilot error: {e}"}
