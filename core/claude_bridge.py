"""
Claude Code CLI bridge — routes NEXUS Web UI chat through Claude Code CLI.

Dual-mode support:
  1. Pure CLI mode (default): uses `claude -p` with stream-json output
  2. SDK mode (fallback): uses claude-agent-sdk for persistent sessions

CLI mode leverages all Claude Code flags:
  --output-format stream-json  — real-time JSONL streaming
  --append-system-prompt       — inject NEXUS context on top of defaults
  --model                      — model selection (sonnet/opus/haiku)
  --max-turns                  — safety limit on agentic rounds
  --max-budget-usd             — cost cap per invocation
  --allowedTools               — tool whitelist with glob patterns
  --mcp-config                 — MCP server injection
  --permission-mode            — auto-approve actions
  --resume / --session-id      — session continuity
  --agents                     — dynamic sub-agent definitions
"""

import asyncio
import json
import logging
import os
import shutil
from typing import AsyncGenerator

from core.cli_base import BaseCliBridge

logger = logging.getLogger(__name__)

DEFAULT_SYSTEM_PROMPT = (
    "You are NEXUS — a personal AI assistant. "
    "You speak Russian by default unless the user switches to another language. "
    "You are helpful, knowledgeable, warm and direct. "
    "You can use tools when needed: search the web, read/write files, run commands. "
    "Keep answers concise unless the user asks for detail."
)


class ClaudeBridge(BaseCliBridge):
    """Manages Claude Code CLI for Web UI chat.

    Primary mode: Pure CLI via `claude -p --output-format stream-json`.
    Fallback mode: claude-agent-sdk (if USE_SDK=True).
    """

    _cli_name = "claude"

    DEFAULT_TOOLS = [
        "Read",
        "Write",
        "Edit",
        "Bash",
        "WebSearch",
        "WebFetch",
        "Glob",
        "Grep",
    ]

    def __init__(
        self,
        system_prompt: str = "",
        model: str = "",
        allowed_tools: list[str] | None = None,
        *,
        # New CLI-specific parameters
        output_format: str = "stream-json",
        max_turns: int = 15,
        max_budget_usd: float = 5.0,
        permission_mode: str = "bypassPermissions",
        mcp_config: str = "",
        env_overrides: dict[str, str] | None = None,
        include_partial: bool = True,
        session_id: str = "",
        use_sdk: bool = False,
        agents_json: str = "",
        disallowed_tools: list[str] | None = None,
        add_dirs: list[str] | None = None,
        fallback_model: str = "",
    ):
        # Initialize base with env overrides
        # NOTE: We remove ANTHROPIC_API_KEY in _build_env() to force OAuth.
        # Setting it to "" breaks auth — CLI sees it as invalid key.
        default_env: dict[str, str] = {}
        if env_overrides:
            default_env.update(env_overrides)
        super().__init__(cli_name="claude", env_overrides=default_env)

        self._system_prompt = system_prompt or DEFAULT_SYSTEM_PROMPT
        self._model = model or ""
        self._allowed_tools = allowed_tools or self.DEFAULT_TOOLS
        self._output_format = output_format
        self._max_turns = max(1, int(max_turns))
        self._max_budget_usd = float(max_budget_usd) if max_budget_usd > 0 else 0
        self._permission_mode = permission_mode or "bypassPermissions"
        self._mcp_config = mcp_config.strip() if mcp_config else ""
        self._include_partial = include_partial
        self._session_id = session_id.strip() if session_id else ""
        self._use_sdk = use_sdk
        self._agents_json = agents_json.strip() if agents_json else ""
        self._disallowed_tools = disallowed_tools or []
        self._add_dirs = add_dirs or []
        self._fallback_model = fallback_model.strip() if fallback_model else ""
        self._last_session_id = ""

        # SDK client (lazy, only if use_sdk=True)
        self._sdk_client = None
        self._sdk_connected = False
        self._lock = asyncio.Lock()

    def _build_env(self) -> dict[str, str]:
        """Build env for Claude CLI subprocess.

        - Remove ANTHROPIC_API_KEY to force OAuth (not API credits)
        - Remove CLAUDECODE to avoid "nested session" block (CLI v2.1+)
        """
        env = dict(os.environ)
        if self._env_overrides:
            env.update(self._env_overrides)
        env.pop("ANTHROPIC_API_KEY", None)
        env.pop("CLAUDECODE", None)
        return env

    def _build_cli_args(
        self, message: str, *, continue_session: bool = False
    ) -> list[str]:
        """Build the full CLI argument list for `claude -p`."""
        args: list[str] = ["-p"]

        # Output format
        args.extend(["--output-format", self._output_format])

        # --verbose required for stream-json with --print (Claude CLI v2.1+)
        if self._output_format == "stream-json":
            args.append("--verbose")

        # System prompt (append, not replace — preserves Claude Code defaults)
        if self._system_prompt:
            args.extend(["--append-system-prompt", self._system_prompt])

        # Model
        if self._model:
            args.extend(["--model", self._model])

        # Fallback model
        if self._fallback_model:
            args.extend(["--fallback-model", self._fallback_model])

        # Max turns (safety limit)
        if self._max_turns > 0:
            args.extend(["--max-turns", str(self._max_turns)])

        # Budget cap
        if self._max_budget_usd > 0:
            args.extend(["--max-budget-usd", f"{self._max_budget_usd:.2f}"])

        # Permission mode
        if self._permission_mode:
            args.extend(["--permission-mode", self._permission_mode])

        # Tool permissions
        if self._allowed_tools:
            args.append("--allowedTools")
            args.extend(self._allowed_tools)

        if self._disallowed_tools:
            args.append("--disallowedTools")
            args.extend(self._disallowed_tools)

        # MCP config
        if self._mcp_config and os.path.isfile(self._mcp_config):
            args.extend(["--mcp-config", self._mcp_config])

        # Partial messages for streaming
        if self._include_partial and self._output_format == "stream-json":
            args.append("--include-partial-messages")

        # Session continuity
        if continue_session and self._last_session_id:
            args.extend(["--resume", self._last_session_id])
        elif self._session_id:
            args.extend(["--session-id", self._session_id])

        # Dynamic sub-agents
        if self._agents_json:
            args.extend(["--agents", self._agents_json])

        # Additional directories
        if self._add_dirs:
            args.append("--add-dir")
            args.extend(self._add_dirs)

        # No session persistence for ephemeral calls
        # args.append("--no-session-persistence")

        # The actual prompt message — appended as arg for short prompts,
        # or passed via stdin for long ones (Windows cmd.exe 8191 char limit).
        if len(message) <= 4000:
            args.append(message)

        return args

    async def stream_response(
        self, message: str, *, continue_session: bool = False
    ) -> AsyncGenerator[dict, None]:
        """
        Send a message to Claude CLI and yield WebSocket-compatible events.

        Yields dicts with types:
          {"type": "chunk", "data": "text..."}
          {"type": "tool", "name": "ToolName"}
          {"type": "done", "model": "...", "provider": "claude-code", ...}
          {"type": "error", "message": "..."}
        """
        # SDK mode fallback
        if self._use_sdk:
            async for event in self._stream_via_sdk(message):
                yield event
            return

        # Pure CLI mode
        if not self.is_available:
            yield {"type": "error", "message": "Claude CLI not found in PATH"}
            return

        args = self._build_cli_args(message, continue_session=continue_session)
        # Pass long prompts via stdin to avoid Windows cmd.exe char limit
        stdin_data = message if len(message) > 4000 else ""

        try:
            if self._output_format == "stream-json":
                async for event in self._stream_json(args, stdin_data=stdin_data):
                    yield event
            elif self._output_format == "json":
                async for event in self._run_json(args):
                    yield event
            else:
                async for event in self._run_text(args):
                    yield event
        except Exception as e:
            logger.error("ClaudeBridge CLI error: %s", e, exc_info=True)
            yield {"type": "error", "message": f"Claude error: {e}"}

    async def _stream_json(
        self, args: list[str], stdin_data: str = ""
    ) -> AsyncGenerator[dict, None]:
        """Parse stream-json (JSONL) output from claude -p."""
        model = self._model or "claude"
        session_id = ""
        total_cost = 0.0
        input_tokens = 0
        output_tokens = 0

        async for line in self._run_stream_lines(
            args, timeout_s=300.0, stdin_data=stdin_data
        ):
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                # Non-JSON line — emit as text chunk
                yield {"type": "chunk", "data": line}
                continue

            etype = event.get("type", "")

            # Stream events (token-by-token)
            if etype == "stream_event":
                inner = event.get("event", {})
                inner_type = inner.get("type", "")

                if inner_type == "content_block_delta":
                    delta = inner.get("delta", {})
                    if delta.get("type") == "text_delta":
                        text = delta.get("text", "")
                        if text:
                            yield {"type": "chunk", "data": text}

                elif inner_type == "content_block_start":
                    cb = inner.get("content_block", {})
                    if cb.get("type") == "tool_use":
                        yield {"type": "tool", "name": cb.get("name", "unknown")}

                elif inner_type == "message_start":
                    msg = inner.get("message", {})
                    model = msg.get("model", model)

            # Result event (final)
            elif etype == "result":
                result = event.get("result", "")
                session_id = event.get("session_id", "")
                cost = event.get("cost_usd", 0.0) or event.get("total_cost_usd", 0.0)
                if cost:
                    total_cost = float(cost)

                usage = event.get("usage", {})
                if usage:
                    input_tokens = usage.get("input_tokens", 0)
                    output_tokens = usage.get("output_tokens", 0)

                # Save session for continuity
                if session_id:
                    self._last_session_id = session_id

                # If result text wasn't already streamed
                if result and isinstance(result, str):
                    # Only emit if we didn't get stream events
                    pass  # Text was already streamed via deltas

            # Message events (non-streaming)
            elif etype == "message":
                content = event.get("content", "")
                if isinstance(content, str) and content:
                    yield {"type": "chunk", "data": content}
                elif isinstance(content, list):
                    for block in content:
                        if isinstance(block, dict):
                            if block.get("type") == "text":
                                yield {"type": "chunk", "data": block.get("text", "")}
                            elif block.get("type") == "tool_use":
                                yield {
                                    "type": "tool",
                                    "name": block.get("name", "unknown"),
                                }

            # Error events
            elif etype == "error":
                yield {
                    "type": "error",
                    "message": event.get("message", "Claude CLI error"),
                }

        # Final done event
        yield {
            "type": "done",
            "session_id": session_id,
            "model": model,
            "provider": "claude-code",
            "total_tokens": input_tokens + output_tokens,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cost_usd": total_cost,
            "context_pct": 0,
        }

    async def _run_json(self, args: list[str]) -> AsyncGenerator[dict, None]:
        """Run claude -p --output-format json and parse the single JSON result."""
        code, text = await self._run_capture(args, timeout_s=300.0)

        if code != 0:
            yield {
                "type": "error",
                "message": text or f"claude exited with code {code}",
            }
            return

        try:
            result = json.loads(text)
            response_text = result.get("result", "")
            session_id = result.get("session_id", "")

            if session_id:
                self._last_session_id = session_id

            if response_text:
                yield {"type": "chunk", "data": response_text}

            yield {
                "type": "done",
                "session_id": session_id,
                "model": self._model or "claude",
                "provider": "claude-code",
                "total_tokens": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": 0.0,
                "context_pct": 0,
            }
        except json.JSONDecodeError:
            # Not valid JSON — treat as plain text
            if text:
                yield {"type": "chunk", "data": text}
            yield {
                "type": "done",
                "model": self._model or "claude",
                "provider": "claude-code",
                "total_tokens": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "context_pct": 0,
            }

    async def _run_text(self, args: list[str]) -> AsyncGenerator[dict, None]:
        """Run claude -p --output-format text and yield the result."""
        code, text = await self._run_capture(args, timeout_s=300.0)

        if code != 0 and not text:
            yield {"type": "error", "message": f"claude exited with code {code}"}
            return

        if text:
            yield {"type": "chunk", "data": text}

        yield {
            "type": "done",
            "model": self._model or "claude",
            "provider": "claude-code",
            "total_tokens": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "context_pct": 0,
        }

    async def _stream_via_sdk(self, message: str) -> AsyncGenerator[dict, None]:
        """Fallback: stream via claude-agent-sdk (persistent session)."""
        try:
            from claude_agent_sdk import (
                CLINotFoundError,
                ClaudeSDKClient,
                ClaudeAgentOptions,
                AssistantMessage,
                ResultMessage,
                TextBlock,
                ToolUseBlock,
            )
            from claude_agent_sdk.types import StreamEvent
        except ImportError:
            yield {
                "type": "error",
                "message": "claude-agent-sdk not installed. Use CLI mode.",
            }
            return

        if not self._sdk_connected or self._sdk_client is None:
            async with self._lock:
                if not self._sdk_connected or self._sdk_client is None:
                    options = ClaudeAgentOptions(
                        system_prompt=self._system_prompt,
                        model=self._model or None,
                        permission_mode="bypassPermissions",
                        allowed_tools=self._allowed_tools,
                        include_partial_messages=True,
                        env={"ANTHROPIC_API_KEY": ""},
                    )
                    self._sdk_client = ClaudeSDKClient(options=options)
                    try:
                        await self._sdk_client.connect()
                    except CLINotFoundError:
                        self._sdk_client = None
                        yield {"type": "error", "message": "Claude CLI not found"}
                        return
                    self._sdk_connected = True

        try:
            await self._sdk_client.query(message)
        except Exception as e:
            yield {"type": "error", "message": f"Claude SDK error: {e}"}
            await self.disconnect()
            return

        model = self._model or "claude"
        session_id = ""
        total_cost = 0.0
        got_stream = False

        try:
            async for msg in self._sdk_client.receive_response():
                if isinstance(msg, StreamEvent):
                    event = msg.event
                    session_id = msg.session_id
                    etype = event.get("type", "")

                    if etype == "content_block_delta":
                        delta = event.get("delta", {})
                        if delta.get("type") == "text_delta":
                            text = delta.get("text", "")
                            if text:
                                got_stream = True
                                yield {"type": "chunk", "data": text}
                    elif etype == "content_block_start":
                        cb = event.get("content_block", {})
                        if cb.get("type") == "tool_use":
                            got_stream = True
                            yield {"type": "tool", "name": cb.get("name", "unknown")}

                elif isinstance(msg, AssistantMessage):
                    model = getattr(msg, "model", "claude")
                    if not got_stream:
                        for block in msg.content:
                            if isinstance(block, TextBlock):
                                yield {"type": "chunk", "data": block.text}
                            elif isinstance(block, ToolUseBlock):
                                yield {"type": "tool", "name": block.name}
                    got_stream = False

                elif isinstance(msg, ResultMessage):
                    session_id = msg.session_id
                    total_cost = msg.total_cost_usd or 0.0
                    usage = msg.usage or {}
                    inp = usage.get("input_tokens", 0)
                    out = usage.get("output_tokens", 0)
                    yield {
                        "type": "done",
                        "session_id": session_id,
                        "model": model,
                        "provider": "claude-code",
                        "total_tokens": usage.get("total_tokens", inp + out),
                        "input_tokens": inp,
                        "output_tokens": out,
                        "cost_usd": total_cost,
                        "context_pct": 0,
                    }
                    return

        except Exception as e:
            logger.error("ClaudeBridge SDK stream error: %s", e, exc_info=True)
            yield {"type": "error", "message": f"Claude error: {e}"}
            await self.disconnect()

    async def disconnect(self) -> None:
        """Shut down SDK client subprocess."""
        if self._sdk_client is not None:
            try:
                await self._sdk_client.disconnect()
            except Exception as e:
                logger.warning("ClaudeBridge disconnect error: %s", e)
            finally:
                self._sdk_client = None
                self._sdk_connected = False

    @property
    def is_connected(self) -> bool:
        return self._sdk_connected

    @property
    def last_session_id(self) -> str:
        return self._last_session_id
