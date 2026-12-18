"""CLI-to-NEXUS tool proxy.

Allows CLI backends (Codex/Claude/Cursor) to call NEXUS ToolRegistry tools,
including MCP tools registered in the same registry, via a lightweight text
protocol.
"""

from __future__ import annotations

import inspect
import json
import logging
import re
from typing import Any, Awaitable, Callable

from tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

_TOOL_BLOCK_OPEN = "[[NEXUS_TOOL_CALL]]"
_TOOL_BLOCK_CLOSE = "[[/NEXUS_TOOL_CALL]]"
_TOOL_BLOCK_RE = re.compile(
    r"\[\[NEXUS_TOOL_CALL\]\]\s*(\{.*?\})\s*\[\[/NEXUS_TOOL_CALL\]\]",
    re.DOTALL,
)
_WS_RE = re.compile(r"\s+")


class CliToolProxy:
    """Runs a multi-round CLI conversation with optional NEXUS tool execution."""

    def __init__(
        self,
        tool_registry: ToolRegistry | None,
        *,
        max_rounds: int = 4,
        max_tools: int = 24,
        max_result_chars: int = 5000,
        max_calls_per_round: int = 3,
    ):
        self._tools = tool_registry
        self._max_rounds = max(1, int(max_rounds))
        self._max_tools = max(1, int(max_tools))
        self._max_result_chars = max(500, int(max_result_chars))
        self._max_calls_per_round = max(1, int(max_calls_per_round))

    async def run(
        self,
        run_once: Callable[[str], Awaitable[tuple[str, list[str]]]],
        user_prompt: str,
        *,
        system_prompt: str = "",
        on_tool_start: Callable[[str, dict[str, Any]], Any] | None = None,
        on_tool_result: Callable[[str, str, bool], Any] | None = None,
    ) -> tuple[str, list[str]]:
        """Execute CLI call(s), running NEXUS tools when CLI emits tool markers.

        `run_once(prompt)` must return `(assistant_text, cli_tools_used)`.
        """
        base_prompt = self._compose_basic_prompt(user_prompt, system_prompt)
        if self._tools is None:
            text, cli_tools = await run_once(base_prompt)
            return str(text or "").strip(), list(cli_tools or [])

        catalog = self._build_tool_catalog(user_prompt)
        if not catalog:
            text, cli_tools = await run_once(base_prompt)
            return str(text or "").strip(), list(cli_tools or [])

        history: list[str] = [f"User request:\n{str(user_prompt or '').strip()}"]
        all_tools: list[str] = []

        for _ in range(self._max_rounds):
            prompt = self._compose_tool_prompt(
                system_prompt=system_prompt,
                tool_catalog=catalog,
                history=history,
                force_final=False,
            )
            text, cli_tools = await run_once(prompt)
            all_tools.extend(cli_tools or [])

            calls = self._extract_tool_calls(text)
            if not calls:
                return self._strip_tool_blocks(text).strip(), all_tools

            if len(calls) > self._max_calls_per_round:
                calls = calls[: self._max_calls_per_round]

            for name, args in calls:
                await self._emit(on_tool_start, name, args)
                result = await self._tools.execute(name, args)
                result_text = str(result or "")
                await self._emit(
                    on_tool_result,
                    name,
                    result_text,
                    result_text.startswith("Error"),
                )
                all_tools.append(name)

                encoded_args = json.dumps(args, ensure_ascii=False)
                history.append(
                    f"Assistant requested tool:\n{_TOOL_BLOCK_OPEN}\n"
                    f'{{"name":"{name}","arguments":{encoded_args}}}\n{_TOOL_BLOCK_CLOSE}'
                )
                trimmed = result_text
                if len(trimmed) > self._max_result_chars:
                    trimmed = trimmed[: self._max_result_chars] + "\n...[truncated]"
                history.append(f"Tool result ({name}):\n{trimmed}")

        final_prompt = self._compose_tool_prompt(
            system_prompt=system_prompt,
            tool_catalog=catalog,
            history=history,
            force_final=True,
        )
        final_text, cli_tools = await run_once(final_prompt)
        all_tools.extend(cli_tools or [])
        return self._strip_tool_blocks(final_text).strip(), all_tools

    def _build_tool_catalog(self, user_prompt: str) -> str:
        if self._tools is None:
            return ""
        schemas = self._tools.get_openai_schema(user_message=user_prompt) or []
        if not schemas:
            return ""

        lines: list[str] = []
        for item in schemas[: self._max_tools]:
            fn = item.get("function", {}) if isinstance(item, dict) else {}
            name = str(fn.get("name", "")).strip()
            if not name:
                continue
            desc_raw = str(fn.get("description", "")).strip()
            desc = _WS_RE.sub(" ", desc_raw)[:140]
            params = fn.get("parameters") if isinstance(fn, dict) else {}
            if not isinstance(params, dict):
                params = {}
            props = params.get("properties")
            required = params.get("required")
            prop_keys = list(props.keys()) if isinstance(props, dict) else []
            req_keys = list(required) if isinstance(required, list) else []

            line = f"- {name}"
            if desc:
                line += f": {desc}"
            if prop_keys:
                line += f" | args: {', '.join(prop_keys[:6])}"
            if req_keys:
                line += f" | required: {', '.join(req_keys[:4])}"
            lines.append(line)
        return "\n".join(lines)

    @staticmethod
    def _compose_basic_prompt(user_prompt: str, system_prompt: str) -> str:
        user = str(user_prompt or "").strip()
        system = str(system_prompt or "").strip()
        if not system:
            return user
        return f"{system}\n\n{user}"

    def _compose_tool_prompt(
        self,
        *,
        system_prompt: str,
        tool_catalog: str,
        history: list[str],
        force_final: bool,
    ) -> str:
        history_tail = history[-10:]
        instruction = (
            "You can call NEXUS tools.\n"
            f"To call a tool, respond ONLY with one or more blocks in this exact format:\n"
            f"{_TOOL_BLOCK_OPEN}\n"
            '{"name":"tool_name","arguments":{"arg":"value"}}\n'
            f"{_TOOL_BLOCK_CLOSE}\n"
            "No markdown code fences. No extra text when emitting tool calls.\n"
            "If tools are not needed, answer normally.\n"
        )
        if force_final:
            instruction += (
                "Tool round limit reached. Do NOT call tools anymore. "
                "Provide the best final answer using gathered tool results.\n"
            )
        prompt_parts = []
        base_system = str(system_prompt or "").strip()
        if base_system:
            prompt_parts.append(f"System instructions:\n{base_system}")
        prompt_parts.append(instruction)
        prompt_parts.append(f"Available NEXUS tools:\n{tool_catalog}")
        prompt_parts.append("Conversation:\n" + "\n\n".join(history_tail))
        prompt_parts.append("Assistant response:")
        return "\n\n".join(prompt_parts)

    @staticmethod
    def _extract_tool_calls(text: str) -> list[tuple[str, dict[str, Any]]]:
        if not text:
            return []
        calls: list[tuple[str, dict[str, Any]]] = []
        for match in _TOOL_BLOCK_RE.finditer(text):
            payload = match.group(1).strip()
            try:
                parsed = json.loads(payload)
            except Exception:
                logger.debug("Invalid NEXUS tool call payload from CLI: %s", payload[:200])
                continue
            if not isinstance(parsed, dict):
                continue
            name = str(parsed.get("name", "")).strip()
            if not name:
                continue
            args = parsed.get("arguments", {})
            if not isinstance(args, dict):
                args = {}
            calls.append((name, args))
        return calls

    @staticmethod
    def _strip_tool_blocks(text: str) -> str:
        if not text:
            return ""
        return _TOOL_BLOCK_RE.sub("", str(text)).strip()

    @staticmethod
    async def _emit(cb: Callable[..., Any] | None, *args: Any) -> None:
        if cb is None:
            return
        result = cb(*args)
        if inspect.isawaitable(result):
            await result
