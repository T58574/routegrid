"""
Claude Code SDK bridge — routes NEXUS Web UI chat through Claude Code CLI.

Uses claude-agent-sdk (ClaudeSDKClient) for persistent conversation sessions
with streaming support. Messages go: Web UI → WebSocket → FastAPI → here → Claude CLI.
"""

import asyncio
import logging
from typing import AsyncGenerator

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

logger = logging.getLogger(__name__)

DEFAULT_SYSTEM_PROMPT = (
    "You are NEXUS — a personal AI assistant. "
    "You speak Russian by default unless the user switches to another language. "
    "You are helpful, knowledgeable, warm and direct. "
    "You can use tools when needed: search the web, read/write files, run commands. "
    "Keep answers concise unless the user asks for detail."
)


class ClaudeBridge:
    """Manages a ClaudeSDKClient session for Web UI chat."""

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
    ):
        self._system_prompt = system_prompt or DEFAULT_SYSTEM_PROMPT
        self._model = model or None  # None = CLI default
        self._allowed_tools = allowed_tools or self.DEFAULT_TOOLS
        self._client: ClaudeSDKClient | None = None
        self._connected = False
        self._lock = asyncio.Lock()

    async def ensure_connected(self):
        """Lazy-init: create and connect client on first use."""
        if self._connected and self._client is not None:
            return
        async with self._lock:
            if self._connected and self._client is not None:
                return
            options = ClaudeAgentOptions(
                system_prompt=self._system_prompt,
                model=self._model,
                permission_mode="bypassPermissions",
                allowed_tools=self._allowed_tools,
                include_partial_messages=True,
                # Strip ANTHROPIC_API_KEY so CLI uses OAuth subscription,
                # not API credits. NEXUS loads .env into os.environ via
                # dotenv, and the SDK inherits it → "balance too low".
                env={"ANTHROPIC_API_KEY": ""},
            )
            self._client = ClaudeSDKClient(options=options)
            try:
                await self._client.connect()
            except CLINotFoundError:
                self._client = None
                raise RuntimeError(
                    "Claude CLI not found. Install Claude Code: "
                    "https://claude.com/claude-code"
                )
            self._connected = True
            logger.info("ClaudeBridge connected")

    async def disconnect(self):
        """Shut down the client subprocess."""
        if self._client is not None:
            try:
                await self._client.disconnect()
            except Exception as e:
                logger.warning(f"ClaudeBridge disconnect error: {e}")
            finally:
                self._client = None
                self._connected = False
                logger.info("ClaudeBridge disconnected")

    async def stream_response(self, message: str) -> AsyncGenerator[dict, None]:
        """
        Send a message to Claude and yield WebSocket-compatible events.

        Yields dicts with types:
          {"type": "chunk", "data": "text..."}
          {"type": "tool", "name": "ToolName"}
          {"type": "done", "model": "...", "provider": "claude-code", ...}
        """
        await self.ensure_connected()

        try:
            await self._client.query(message)
        except Exception as e:
            logger.error(f"ClaudeBridge query error: {e}")
            yield {"type": "error", "message": f"Claude connection error: {e}"}
            # Reset client for next attempt
            await self.disconnect()
            return

        session_id = ""
        model = self._model or "claude"  # Start with explicitly configured model
        total_cost = 0.0
        got_stream_events = False  # Track if we got partial deltas

        try:
            async for msg in self._client.receive_response():
                # --- Partial streaming events (token-by-token) ---
                if isinstance(msg, StreamEvent):
                    event = msg.event
                    session_id = msg.session_id
                    etype = event.get("type", "")

                    if etype == "content_block_delta":
                        delta = event.get("delta", {})
                        if delta.get("type") == "text_delta":
                            text = delta.get("text", "")
                            if text:
                                got_stream_events = True
                                yield {"type": "chunk", "data": text}

                    elif etype == "content_block_start":
                        cb = event.get("content_block", {})
                        if cb.get("type") == "tool_use":
                            got_stream_events = True
                            tool_name = cb.get("name", "unknown")
                            yield {"type": "tool", "name": tool_name}

                # --- Complete assistant message ---
                elif isinstance(msg, AssistantMessage):
                    model = getattr(msg, "model", "claude")
                    # Only emit text if we didn't get StreamEvents (avoid duplicates)
                    if not got_stream_events:
                        for block in msg.content:
                            if isinstance(block, TextBlock):
                                yield {"type": "chunk", "data": block.text}
                            elif isinstance(block, ToolUseBlock):
                                yield {"type": "tool", "name": block.name}
                    # Reset for next assistant turn (tool use → response cycle)
                    got_stream_events = False

                # --- Final result ---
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
            logger.error(f"ClaudeBridge stream error: {e}", exc_info=True)
            yield {"type": "error", "message": f"Claude error: {e}"}
            # Reset for next attempt
            await self.disconnect()

    @property
    def is_connected(self) -> bool:
        return self._connected
