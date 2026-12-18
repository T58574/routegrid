"""BackendsMixin: agent execution dispatch, timeout/retry, backend runners."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import textwrap
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, AsyncGenerator

from core.multi_orchestrator._errors import classify_error_message, is_error_meta
from core.multi_orchestrator._types import (
    API_TIMEOUT,
    BACKEND_CONFIG_KEYS,
    HARD_CAP_TIMEOUT,
    HEAVY_BACKENDS,
    HEAVY_PROMPT_LIMITS,
    HEAVY_PROMPT_LIMITS_AGGRESSIVE,
    INACTIVITY_TIMEOUT,
    AgentEvent,
    AgentSpec,
    is_coding_prompt,
)

logger = logging.getLogger(__name__)

# -- .nexus/ operator context loading --
_NEXUS_DIR = Path(__file__).resolve().parents[2] / ".nexus"
_nexus_cache: dict[str, str] = {}

_DOMAIN_KEYWORDS: dict[str, tuple[str, ...]] = {
    "frontend": (
        "frontend",
        "web/",
        "css",
        "html",
        ".js",
        "ui ",
        "интерфейс",
        "компонент",
        "модуль js",
        "стиль",
        "hub.js",
        "app.js",
        "chat.js",
    ),
    "poe-intel": (
        "poe",
        "exile",
        "build",
        "currency",
        "ninja",
        "pob",
        "poe_intel",
        "билд",
        "валюта",
        "лига",
        "экономик",
    ),
}


def _load_nexus_file(name: str) -> str:
    """Load a .nexus/ file with caching."""
    if name in _nexus_cache:
        return _nexus_cache[name]
    path = _NEXUS_DIR / name
    try:
        text = path.read_text(encoding="utf-8").strip()
        _nexus_cache[name] = text
        return text
    except FileNotFoundError:
        _nexus_cache[name] = ""
        return ""
    except Exception as e:
        logger.warning("Failed to load .nexus/%s: %s", name, e)
        _nexus_cache[name] = ""
        return ""


def _detect_domains(prompt: str) -> list[str]:
    """Detect relevant domain contexts from prompt text."""
    lower = prompt.lower()
    return [
        domain
        for domain, keywords in _DOMAIN_KEYWORDS.items()
        if any(kw in lower for kw in keywords)
    ]


def build_operator_context(prompt: str, backend: str) -> str:
    """Build .nexus/ context appropriate for the backend type.

    - provider_api / claude_code_cli: full context (SYSTEM + rules + domains)
    - codex/cursor/copilot: compact context (rules only)
    - github_cli: empty (no system prompt support)
    """
    if backend == "github_cli":
        return ""

    compact = backend in ("codex_cli", "cursor_cli", "copilot_cli")

    if compact:
        rules = _load_nexus_file("rules.md")
        if not rules:
            return ""
        # Strip markdown header for compactness
        lines = [ln for ln in rules.split("\n") if not ln.startswith("# ")]
        return "\n".join(lines).strip()

    # Full context for provider_api and claude_code_cli
    parts: list[str] = []
    system = _load_nexus_file("SYSTEM.md")
    if system:
        parts.append(system)
    rules = _load_nexus_file("rules.md")
    if rules:
        parts.append(rules)

    # Domain-specific context
    for domain in _detect_domains(prompt):
        domain_ctx = _load_nexus_file(f"context/{domain}.md")
        if domain_ctx:
            parts.append(domain_ctx)

    return "\n\n".join(parts)


# -- Prompt compaction --
def compact_prompt_for_heavy_backend(
    backend: str, prompt: str, *, aggressive: bool = False
) -> str:
    if backend not in HEAVY_BACKENDS:
        return prompt
    text = (
        str(prompt or "").replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    )
    line_limit = 900 if backend == "claude_code_cli" else 420
    if aggressive:
        line_limit = max(200, line_limit // 2)
    wrapped: list[str] = []
    for line in text.split("\n"):
        if len(line) <= line_limit:
            wrapped.append(line)
        else:
            wrapped.extend(
                textwrap.wrap(
                    line,
                    width=line_limit,
                    break_long_words=True,
                    break_on_hyphens=False,
                    replace_whitespace=False,
                    drop_whitespace=False,
                )
            )
    text = re.sub(r"\n{4,}", "\n\n\n", "\n".join(wrapped))
    if backend == "codex_cli":
        chunk_limit = 900 if not aggressive else 420
        chunks: list[str] = []
        cur_lines: list[str] = []
        cur_len = 0
        for raw_line in text.split("\n"):
            line = raw_line.rstrip()
            if len(line) > chunk_limit:
                if cur_lines:
                    merged = "\n".join(cur_lines).strip()
                    if merged:
                        chunks.append(merged)
                    cur_lines, cur_len = [], 0
                for s in range(0, len(line), chunk_limit):
                    part = line[s : s + chunk_limit].strip()
                    if part:
                        chunks.append(part)
                continue
            nxt = len(line) if not cur_lines else cur_len + 1 + len(line)
            if cur_lines and nxt > chunk_limit:
                merged = "\n".join(cur_lines).strip()
                if merged:
                    chunks.append(merged)
                cur_lines, cur_len = [line], len(line)
                continue
            cur_lines.append(line)
            cur_len = nxt
        if cur_lines:
            merged = "\n".join(cur_lines).strip()
            if merged:
                chunks.append(merged)
        if chunks:
            text = "\n\n---\n\n".join(chunks)
    limits = HEAVY_PROMPT_LIMITS_AGGRESSIVE if aggressive else HEAVY_PROMPT_LIMITS
    max_chars, head_chars, tail_chars = limits.get(backend, (8000, 5600, 1800))
    if len(text) <= max_chars:
        return text
    head, tail = text[:head_chars].rstrip(), text[-tail_chars:].lstrip()
    removed = len(text) - len(head) - len(tail)
    preface = (
        "Prompt was aggressively compacted after backend overflow.\n"
        if aggressive
        else "Prompt was compacted to avoid CLI chunk overflow.\n"
    )
    return f"{preface}Keep the goal and dependencies consistent with the provided context.\n\n{head}\n\n[... {max(removed, 0)} chars omitted by orchestrator ...]\n\n{tail}"


# -- EventEmitter helper --
class _Emitter:
    __slots__ = ("agent", "queue")

    def __init__(self, agent: AgentSpec, queue: asyncio.Queue | None):
        self.agent, self.queue = agent, queue

    async def emit(self, event_type: str, data: str) -> None:
        if self.queue is not None:
            await self.queue.put(
                AgentEvent(
                    agent_id=self.agent.id,
                    agent_name=self.agent.name,
                    event_type=event_type,
                    data=data,
                    timestamp=time.monotonic(),
                )
            )


# -- Generic CLI runner (handles Claude/Codex/Cursor) --
async def _run_cli_backend(
    agent: AgentSpec,
    prompt: str,
    system_prompt: str,
    cli_settings: dict[str, Any],
    event_queue: asyncio.Queue | None,
    cli_tool_proxy: Any | None,
    *,
    backend: str,
    bridge_factory,
    provider_name: str,
    default_model_key: str,
    default_model_fallback: str,
    combine_system: bool = True,
    compact_backend: str | None = None,
) -> tuple[str, dict[str, Any]]:
    model = agent.model or str(cli_settings.get(default_model_key, "") or "").strip()
    bridge = bridge_factory(agent, model, cli_settings)
    done_model = model
    tools: list[str] = []
    em = _Emitter(agent, event_queue)

    async def _run_once(cli_prompt: str) -> tuple[str, list[str]]:
        nonlocal done_model
        if compact_backend:
            original = cli_prompt
            cli_prompt = compact_prompt_for_heavy_backend(compact_backend, cli_prompt)
            if cli_prompt != original:
                logger.info(
                    "Compacted %s prompt from %d to %d chars",
                    backend,
                    len(original),
                    len(cli_prompt),
                )
        chunks: list[str] = []
        round_tools: list[str] = []
        async for event in bridge.stream_response(cli_prompt):
            etype = event.get("type")
            if etype == "chunk":
                chunk_data = str(event.get("data", ""))
                chunks.append(chunk_data)
                await em.emit("output_chunk", chunk_data)
            elif etype == "tool":
                tool_name = str(event.get("name", ""))
                round_tools.append(tool_name)
                await em.emit("tool_use", tool_name)
            elif etype == "done":
                reported = str(event.get("model", "")).strip()
                if reported and reported not in (
                    "default",
                    f"{backend.split('_')[0]}-default",
                    "claude",
                ):
                    done_model = reported
                elif not done_model:
                    done_model = reported or default_model_fallback
                await em.emit("done", "")
            elif etype == "error":
                err = str(event.get("message", f"{provider_name} failed"))
                await em.emit("error", err)
                raise RuntimeError(err)
        text = (
            "\n".join(c for c in chunks if c.strip()).strip()
            if combine_system
            else "".join(chunks).strip()
        )
        return text, round_tools

    try:
        if cli_tool_proxy:
            text, tools = await cli_tool_proxy.run(
                run_once=_run_once,
                user_prompt=prompt,
                system_prompt=system_prompt if combine_system else None,
            )
        elif combine_system:
            full = prompt if not system_prompt else f"{system_prompt}\n\n{prompt}"
            text, tools = await _run_once(full)
        else:
            text, tools = await _run_once(prompt)
    finally:
        if hasattr(bridge, "disconnect"):
            await bridge.disconnect()

    return text, {
        "provider": provider_name,
        "model": done_model or model or default_model_fallback,
        "tools": tools,
        "input_tokens": 0,
        "output_tokens": len(text.split()),
    }


class BackendsMixin:
    async def _run_agent_with_live_events(
        self,
        agent: AgentSpec,
        prompt: str,
        cli_settings: dict[str, Any],
        retries: int = 1,
        run_id: str = "",
    ) -> AsyncGenerator[dict[str, Any], None]:
        event_queue: asyncio.Queue[AgentEvent] = asyncio.Queue()
        if agent.backend not in HEAVY_BACKENDS:
            output, meta = await self._execute_agent_with_timeout(
                agent, prompt, cli_settings, retries=retries, run_id=run_id
            )
            yield {"type": "agent_result", "output": output, "meta": meta}
            return
        result_holder: dict[str, Any] = {}
        error_holder: list[Exception] = []

        async def _run():
            try:
                output, meta = await self._execute_agent_with_timeout(
                    agent,
                    prompt,
                    cli_settings,
                    retries=retries,
                    event_queue=event_queue,
                    run_id=run_id,
                )
                result_holder["output"] = output
                result_holder["meta"] = meta
            except Exception as exc:
                error_holder.append(exc)
            finally:
                await event_queue.put(
                    AgentEvent(
                        agent_id=agent.id,
                        agent_name=agent.name,
                        event_type="_finished",
                        data="",
                        timestamp=time.monotonic(),
                    )
                )

        task = asyncio.create_task(_run())
        while True:
            if run_id and self._check_cancelled(run_id):
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
                return
            try:
                evt = await asyncio.wait_for(event_queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                if task.done():
                    break
                continue
            if evt.event_type == "_finished":
                break
            yield {
                "type": "agent_output",
                "agent_id": evt.agent_id,
                "agent_name": evt.agent_name,
                "event_type": evt.event_type,
                "data": evt.data,
                "timestamp": evt.timestamp,
            }
        if not task.done():
            await task
        if error_holder:
            raise error_holder[0]
        yield {
            "type": "agent_result",
            "output": result_holder.get("output", ""),
            "meta": result_holder.get("meta", {}),
        }

    async def _execute_agent_with_timeout(
        self,
        agent: AgentSpec,
        prompt: str,
        cli_settings: dict[str, Any],
        retries: int = 1,
        event_queue: asyncio.Queue | None = None,
        run_id: str = "",
    ) -> tuple[str, dict[str, Any]]:
        is_heavy = agent.backend in HEAVY_BACKENDS
        max_attempts = max(1, retries)
        attempt = 0
        fallback_retry = bool(agent.model)
        active_agent, active_prompt = agent, prompt
        last_err_msg, last_err_kind = "", "runtime"
        used_model_fb = used_prompt_fb = False
        prompt_retry = agent.backend in HEAVY_BACKENDS
        codex_emergency = agent.backend == "codex_cli"
        while True:
            attempt += 1
            try:
                t0 = time.monotonic()
                if is_heavy:
                    internal_q: asyncio.Queue[AgentEvent] = asyncio.Queue()
                    task = asyncio.create_task(
                        self._execute_agent(
                            active_agent,
                            active_prompt,
                            cli_settings,
                            event_queue=internal_q,
                            run_id=run_id,
                        )
                    )
                    last_activity = time.monotonic()
                    while not task.done():
                        if run_id and self._check_cancelled(run_id):
                            task.cancel()
                            try:
                                await task
                            except (asyncio.CancelledError, Exception):
                                pass
                            raise asyncio.CancelledError(
                                f"Agent '{active_agent.name}' cancelled by user"
                            )
                        if time.monotonic() - t0 > HARD_CAP_TIMEOUT:
                            task.cancel()
                            try:
                                await task
                            except (asyncio.CancelledError, Exception):
                                pass
                            raise asyncio.TimeoutError(
                                f"Agent '{active_agent.name}' hit hard cap {HARD_CAP_TIMEOUT}s"
                            )
                        remaining = max(
                            0.1, INACTIVITY_TIMEOUT - (time.monotonic() - last_activity)
                        )
                        try:
                            evt = await asyncio.wait_for(
                                internal_q.get(), timeout=remaining
                            )
                        except asyncio.TimeoutError:
                            task.cancel()
                            try:
                                await task
                            except (asyncio.CancelledError, Exception):
                                pass
                            silence = round(time.monotonic() - last_activity, 1)
                            raise asyncio.TimeoutError(
                                f"Agent '{active_agent.name}': no output for {silence}s (inactivity timeout)"
                            )
                        last_activity = time.monotonic()
                        if event_queue is not None:
                            await event_queue.put(evt)
                    output, meta = await task
                else:
                    output, meta = await asyncio.wait_for(
                        self._execute_agent(
                            active_agent,
                            active_prompt,
                            cli_settings,
                            run_id=run_id,
                        ),
                        timeout=API_TIMEOUT,
                    )
                meta["elapsed_s"] = round(time.monotonic() - t0, 2)
                meta["attempt"] = attempt
                if used_model_fb:
                    meta["used_fallback_model"] = True
                if used_prompt_fb:
                    meta["used_prompt_compaction_fallback"] = True
                return output, meta
            except asyncio.TimeoutError as te:
                last_err_msg = str(te) or f"Agent '{active_agent.name}' timed out"
                last_err_kind = "timeout"
                logger.warning(
                    "Agent '%s' timeout (attempt %d/%d): %s",
                    active_agent.name,
                    attempt,
                    max_attempts,
                    last_err_msg,
                )
            except Exception as e:
                last_err_msg = str(e).strip() or "unknown failure"
                last_err_kind = classify_error_message(last_err_msg)
                logger.warning(
                    "Agent '%s' failed (attempt %d/%d): %s",
                    active_agent.name,
                    attempt,
                    max_attempts,
                    e,
                )
                if (
                    last_err_kind == "invalid_model"
                    and fallback_retry
                    and active_agent.model
                ):
                    active_agent = replace(active_agent, model="")
                    fallback_retry = False
                    used_model_fb = True
                    continue
                if (
                    last_err_kind == "prompt_overflow"
                    and prompt_retry
                    and active_agent.backend in HEAVY_BACKENDS
                ):
                    compacted = compact_prompt_for_heavy_backend(
                        active_agent.backend, active_prompt, aggressive=True
                    )
                    prompt_retry = False
                    if compacted != active_prompt:
                        logger.warning(
                            "Agent '%s' prompt overflow; aggressive compaction %d→%d chars.",
                            active_agent.name,
                            len(active_prompt),
                            len(compacted),
                        )
                        active_prompt = compacted
                        used_prompt_fb = True
                        continue
                if (
                    last_err_kind == "prompt_overflow"
                    and codex_emergency
                    and active_agent.backend == "codex_cli"
                ):
                    from core.multi_orchestrator._errors import (
                        build_codex_emergency_prompt,
                    )

                    emergency = compact_prompt_for_heavy_backend(
                        "codex_cli",
                        build_codex_emergency_prompt(active_prompt),
                        aggressive=True,
                    )
                    codex_emergency = False
                    if emergency != active_prompt:
                        logger.warning(
                            "Agent '%s' Codex emergency compaction %d→%d chars.",
                            active_agent.name,
                            len(active_prompt),
                            len(emergency),
                        )
                        active_prompt = emergency
                        used_prompt_fb = True
                        continue
            if attempt >= max_attempts:
                break
        return f"[ERROR: {last_err_msg or 'unknown failure'}]", {
            "provider": "error",
            "model": "",
            "tools": [],
            "elapsed_s": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "error_kind": last_err_kind,
            "error_message": last_err_msg or "unknown failure",
            "attempt": attempt,
            "used_fallback_model": used_model_fb,
            "used_prompt_compaction_fallback": used_prompt_fb,
        }

    async def _execute_agent(
        self,
        agent: AgentSpec,
        prompt: str,
        cli_settings: dict[str, Any],
        event_queue: asyncio.Queue | None = None,
        run_id: str = "",
    ) -> tuple[str, dict[str, Any]]:
        backend = agent.backend
        original_prompt = prompt
        prompt = compact_prompt_for_heavy_backend(backend, prompt)
        if prompt != original_prompt:
            logger.info(
                "Compacted prompt for '%s' from %d to %d chars",
                backend,
                len(original_prompt),
                len(prompt),
            )
        role_prompt = self._roles.get(agent.role, "")
        lang = "ALWAYS respond in Russian."
        operator_ctx = build_operator_context(prompt, backend)
        ctx_parts = [
            p for p in [role_prompt, operator_ctx, agent.system_prompt, lang] if p
        ]
        sys_prompt = "\n\n".join(ctx_parts).strip()
        if backend == "provider_api":
            return await self._run_provider_agent(
                agent, prompt, sys_prompt, run_id=run_id
            )
        if backend == "claude_code_cli":
            return await self._run_claude_agent(
                agent, prompt, sys_prompt, cli_settings, event_queue
            )
        if backend == "codex_cli":
            return await self._run_codex_agent(
                agent, prompt, sys_prompt, cli_settings, event_queue
            )
        if backend == "cursor_cli":
            return await self._run_cursor_agent(
                agent, prompt, sys_prompt, cli_settings, event_queue
            )
        if backend == "copilot_cli":
            return await self._run_copilot_agent(
                agent, prompt, sys_prompt, cli_settings, event_queue
            )
        if backend == "github_cli":
            return await self._run_github_agent(
                agent, prompt, sys_prompt, cli_settings, event_queue
            )
        raise RuntimeError(f"Unsupported backend: {backend}")

    async def _run_provider_agent(
        self,
        agent: AgentSpec,
        prompt: str,
        system_prompt: str,
        *,
        run_id: str = "",
    ) -> tuple[str, dict[str, Any]]:
        from providers.base import Message, TaskType

        task_type = TaskType.CODING if is_coding_prompt(prompt) else TaskType.REASONING
        tier = getattr(agent, "tier", 0) or 0
        if tier > 0:
            prefer_light, max_tier = False, tier
        else:
            prefer_light = self._decompose_settings.get("prefer_light_models", True)
            max_tier = 3
        provider, model = None, ""
        if agent.provider:
            provider = self.router.providers.get(agent.provider)
            if provider:
                model = agent.model or provider.get_model_for_task(
                    task_type, light=prefer_light, max_tier=max_tier
                )
        if provider is None:
            route = self.router.select_provider(
                task_type,
                prefer_light=prefer_light,
                needs_tools=False,
                max_tier=max_tier,
            )
            if not route:
                raise RuntimeError("No available provider for provider_api agent")
            provider, model = route
        if not model:
            model = provider.get_model_for_task(
                task_type, light=prefer_light, max_tier=max_tier
            )
            if not model:
                raise RuntimeError(f"No model available for provider: {provider.name}")
        if self._llm_gateway is None:
            raise RuntimeError("No llm gateway configured for provider_api agent")
        messages = []
        if system_prompt:
            messages.append(Message(role="system", content=system_prompt))
        messages.append(Message(role="user", content=prompt))
        result, _, _ = await self._llm_gateway.complete(
            messages,
            task_type,
            provider=provider,
            model=model,
            prefer_light=prefer_light,
            max_tier=max_tier,
            purpose="multi_orchestrator_provider_agent",
            run_id=run_id,
        )
        if result is None:
            raise RuntimeError("No provider available for provider_api agent")
        text = (result.content or "").strip()
        return text, {
            "provider": provider.name,
            "model": model,
            "tools": [],
            "input_tokens": getattr(result, "input_tokens", 0) or 0,
            "output_tokens": getattr(result, "output_tokens", 0) or 0,
        }

    async def _run_claude_agent(
        self,
        agent: AgentSpec,
        prompt: str,
        system_prompt: str,
        cli_settings: dict[str, Any],
        event_queue: asyncio.Queue | None = None,
    ) -> tuple[str, dict[str, Any]]:
        from core.claude_bridge import ClaudeBridge

        model = agent.model or str(cli_settings.get("claude_model", "")).strip()
        allowed_tools = cli_settings.get("claude_allowed_tools")
        if not isinstance(allowed_tools, list) or not allowed_tools:
            allowed_tools = ClaudeBridge.DEFAULT_TOOLS
        bridge = ClaudeBridge(
            system_prompt=system_prompt, model=model, allowed_tools=allowed_tools
        )

        def _factory(a, m, cs):
            return bridge

        return await _run_cli_backend(
            agent,
            prompt,
            system_prompt,
            cli_settings,
            event_queue,
            self._cli_tool_proxy,
            backend="claude_code_cli",
            bridge_factory=_factory,
            provider_name="claude-code",
            default_model_key="claude_model",
            default_model_fallback="claude",
            combine_system=False,
        )

    async def _run_codex_agent(
        self,
        agent: AgentSpec,
        prompt: str,
        system_prompt: str,
        cli_settings: dict[str, Any],
        event_queue: asyncio.Queue | None = None,
    ) -> tuple[str, dict[str, Any]]:
        from core.codex_bridge import CodexBridge

        model = agent.model or str(cli_settings.get("codex_model", "")).strip()
        working_dir = str(cli_settings.get("codex_working_dir", "")).strip()
        if not working_dir:
            try:
                working_dir = os.getcwd()
            except Exception:
                working_dir = ""
        bridge = CodexBridge(
            model=model,
            sandbox=str(cli_settings.get("codex_sandbox", "workspace-write")).strip()
            or "workspace-write",
            approval=str(cli_settings.get("codex_approval", "never")).strip()
            or "never",
            working_dir=working_dir,
            skip_git_repo_check=True,
        )

        def _factory(a, m, cs):
            return bridge

        return await _run_cli_backend(
            agent,
            prompt,
            system_prompt,
            cli_settings,
            event_queue,
            self._cli_tool_proxy,
            backend="codex_cli",
            bridge_factory=_factory,
            provider_name="codex-cli",
            default_model_key="codex_model",
            default_model_fallback="codex-default",
            combine_system=True,
            compact_backend="codex_cli",
        )

    async def _run_cursor_agent(
        self,
        agent: AgentSpec,
        prompt: str,
        system_prompt: str,
        cli_settings: dict[str, Any],
        event_queue: asyncio.Queue | None = None,
    ) -> tuple[str, dict[str, Any]]:
        from core.cursor_bridge import CursorBridge

        model = agent.model or str(cli_settings.get("cursor_model", "")).strip()
        working_dir = str(cli_settings.get("cursor_working_dir", "")).strip()
        if not working_dir:
            try:
                working_dir = os.getcwd()
            except Exception:
                working_dir = ""
        bridge = CursorBridge(
            model=model,
            cmd=str(cli_settings.get("cursor_cmd", "") or "agent").strip() or "agent",
            print_mode=bool(cli_settings.get("cursor_print_mode", True)),
            working_dir=working_dir,
        )

        def _factory(a, m, cs):
            return bridge

        return await _run_cli_backend(
            agent,
            prompt,
            system_prompt,
            cli_settings,
            event_queue,
            self._cli_tool_proxy,
            backend="cursor_cli",
            bridge_factory=_factory,
            provider_name="cursor-cli",
            default_model_key="cursor_model",
            default_model_fallback="cursor-default",
            combine_system=True,
            compact_backend="cursor_cli",
        )

    async def _run_copilot_agent(
        self,
        agent: AgentSpec,
        prompt: str,
        system_prompt: str,
        cli_settings: dict[str, Any],
        event_queue: asyncio.Queue | None = None,
    ) -> tuple[str, dict[str, Any]]:
        from core.copilot_bridge import CopilotBridge

        model = agent.model or str(cli_settings.get("copilot_model", "")).strip()
        working_dir = str(cli_settings.get("copilot_working_dir", "")).strip()
        if not working_dir:
            try:
                working_dir = os.getcwd()
            except Exception:
                working_dir = ""
        bridge = CopilotBridge(
            model=model,
            system_prompt="",  # system_prompt passed via combine_system
            autopilot=bool(cli_settings.get("copilot_autopilot", True)),
            allow_all=bool(cli_settings.get("copilot_allow_all", True)),
            silent=bool(cli_settings.get("copilot_silent", True)),
            working_dir=working_dir,
        )

        def _factory(a, m, cs):
            return bridge

        return await _run_cli_backend(
            agent,
            prompt,
            system_prompt,
            cli_settings,
            event_queue,
            self._cli_tool_proxy,
            backend="copilot_cli",
            bridge_factory=_factory,
            provider_name="copilot-cli",
            default_model_key="copilot_model",
            default_model_fallback="copilot-default",
            combine_system=True,
            compact_backend="copilot_cli",
        )

    async def _run_github_agent(
        self,
        agent: AgentSpec,
        prompt: str,
        system_prompt: str,
        cli_settings: dict[str, Any],
        event_queue: asyncio.Queue | None = None,
    ) -> tuple[str, dict[str, Any]]:
        from core.github_cli_bridge import GitHubCliBridge

        working_dir = str(cli_settings.get("github_working_dir", "")).strip()
        if not working_dir:
            try:
                working_dir = os.getcwd()
            except Exception:
                working_dir = ""
        em = _Emitter(agent, event_queue)
        bridge = GitHubCliBridge(working_dir=working_dir)
        chunks: list[str] = []
        try:
            async for event in bridge.stream_response(prompt):
                etype = event.get("type")
                if etype == "chunk":
                    chunk_data = str(event.get("data", ""))
                    chunks.append(chunk_data)
                    await em.emit("output_chunk", chunk_data)
                elif etype == "done":
                    await em.emit("done", "")
                elif etype == "error":
                    err = str(event.get("message", "GitHub CLI failed"))
                    await em.emit("error", err)
                    raise RuntimeError(err)
        except Exception as e:
            if "not found in PATH" in str(e):
                raise RuntimeError(
                    "GitHub CLI (gh) not found in PATH. Install: https://cli.github.com"
                )
            raise
        text = "\n".join(c for c in chunks if c.strip()).strip()
        return text, {
            "provider": "github-cli",
            "model": "gh",
            "tools": [],
            "input_tokens": 0,
            "output_tokens": len(text.split()),
        }
