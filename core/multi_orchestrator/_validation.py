"""ValidationMixin: preflight agent sanitization and smoke tests."""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any

from core.multi_orchestrator._errors import collect_provider_models, is_error_meta
from core.multi_orchestrator._types import (
    BACKEND_CONFIG_KEYS,
    HEAVY_BACKENDS,
    AgentSpec,
    build_smoke_prompt,
    is_valid_claude_model_id,
    should_run_heavy_smoke,
    smoke_timeout,
)

logger = logging.getLogger(__name__)


async def _validate_cli_backend(
    sanitized: list[AgentSpec],
    indices: list[int],
    backend: str,
    bridge_factory,
    cli_settings: dict[str, Any],
    warnings: list[str],
) -> None:
    """Generic CLI backend model validation (Codex/Cursor). Mutates sanitized & cli_settings."""
    cfg_key = BACKEND_CONFIG_KEYS.get(backend, "")
    default_model = str(cli_settings.get(cfg_key, "") or "").strip()
    requested = {
        str(sanitized[i].model or "").strip()
        for i in indices
        if str(sanitized[i].model or "").strip()
    }
    if default_model:
        requested.add(default_model)
    if not requested:
        return
    bridge = bridge_factory(cli_settings)
    if not bridge.is_available:
        warnings.append(f"Preflight: {backend} CLI is not available in PATH.")
        return
    result = await bridge.list_models()
    if not result.get("ok"):
        warnings.append(
            f"Preflight: {backend} model validation skipped ({result.get('error', 'unknown error')})."
        )
        return
    available = {
        str(item.get("id", "") or "").strip()
        for item in result.get("models", [])
        if isinstance(item, dict) and str(item.get("id", "") or "").strip()
    }
    if not available:
        return
    if default_model and default_model not in available:
        cli_settings[cfg_key] = ""
        warnings.append(
            f"Preflight: default {backend} model '{default_model}' is not available; falling back to CLI default."
        )
    for idx in indices:
        req = str(sanitized[idx].model or "").strip()
        if req and req not in available:
            warnings.append(
                f"Preflight: agent '{sanitized[idx].name}' requested unavailable {backend} model '{req}'; model override removed."
            )
            sanitized[idx] = replace(sanitized[idx], model="")


class ValidationMixin:
    async def _preflight_sanitize_agents(
        self, agents: list[AgentSpec], cli_settings: dict[str, Any]
    ) -> tuple[list[AgentSpec], list[str]]:
        sanitized = list(agents)
        warnings: list[str] = []
        # provider_api validation
        for idx, agent in enumerate(sanitized):
            if agent.backend != "provider_api":
                continue
            if agent.model and not agent.provider:
                warnings.append(
                    f"Preflight: agent '{agent.name}' specified model '{agent.model}' without provider; model override removed."
                )
                sanitized[idx] = replace(agent, model="")
                agent = sanitized[idx]
            if agent.provider and agent.provider not in self.router.providers:
                warnings.append(
                    f"Preflight: agent '{agent.name}' references unknown provider '{agent.provider}'; overrides removed."
                )
                sanitized[idx] = replace(agent, provider="", model="")
                continue
            if agent.provider and agent.model:
                provider = self.router.providers.get(agent.provider)
                declared = collect_provider_models(provider) if provider else set()
                if declared and agent.model not in declared:
                    warnings.append(
                        f"Preflight: agent '{agent.name}' model '{agent.model}' not in provider '{agent.provider}'; model override removed."
                    )
                    sanitized[idx] = replace(agent, model="")
        # Claude model validation
        claude_idx = [
            i for i, a in enumerate(sanitized) if a.backend == "claude_code_cli"
        ]
        if claude_idx:
            default_claude = str(cli_settings.get("claude_model", "") or "").strip()
            if default_claude and not is_valid_claude_model_id(default_claude):
                cli_settings["claude_model"] = ""
                warnings.append(
                    f"Preflight: default Claude model '{default_claude}' has invalid format; falling back to Claude CLI default model."
                )
            for idx in claude_idx:
                req = str(sanitized[idx].model or "").strip()
                if req and not is_valid_claude_model_id(req):
                    warnings.append(
                        f"Preflight: agent '{sanitized[idx].name}' requested invalid Claude model id '{req}'; model override removed."
                    )
                    sanitized[idx] = replace(sanitized[idx], model="")
        # Codex validation
        codex_idx = [i for i, a in enumerate(sanitized) if a.backend == "codex_cli"]
        if codex_idx:
            from core.codex_bridge import CodexBridge

            def _codex_factory(cs):
                return CodexBridge(
                    model=str(cs.get("codex_model", "") or "").strip(),
                    sandbox=str(
                        cs.get("codex_sandbox", "workspace-write") or "workspace-write"
                    ),
                    approval=str(cs.get("codex_approval", "never") or "never"),
                    working_dir=str(cs.get("codex_working_dir", "") or ""),
                    skip_git_repo_check=True,
                )

            await _validate_cli_backend(
                sanitized,
                codex_idx,
                "codex_cli",
                _codex_factory,
                cli_settings,
                warnings,
            )
        # Cursor validation
        cursor_idx = [i for i, a in enumerate(sanitized) if a.backend == "cursor_cli"]
        if cursor_idx:
            from core.cursor_bridge import CursorBridge

            def _cursor_factory(cs):
                return CursorBridge(
                    model=str(cs.get("cursor_model", "") or "").strip(),
                    cmd=str(cs.get("cursor_cmd", "") or "agent"),
                    print_mode=bool(cs.get("cursor_print_mode", True)),
                    working_dir=str(cs.get("cursor_working_dir", "") or ""),
                )

            await _validate_cli_backend(
                sanitized,
                cursor_idx,
                "cursor_cli",
                _cursor_factory,
                cli_settings,
                warnings,
            )
        # Copilot validation
        copilot_idx = [i for i, a in enumerate(sanitized) if a.backend == "copilot_cli"]
        if copilot_idx:
            from core.copilot_bridge import CopilotBridge

            def _copilot_factory(cs):
                return CopilotBridge(
                    model=str(cs.get("copilot_model", "") or "").strip(),
                    autopilot=bool(cs.get("copilot_autopilot", True)),
                    allow_all=bool(cs.get("copilot_allow_all", True)),
                    silent=bool(cs.get("copilot_silent", True)),
                    working_dir=str(cs.get("copilot_working_dir", "") or ""),
                )

            await _validate_cli_backend(
                sanitized,
                copilot_idx,
                "copilot_cli",
                _copilot_factory,
                cli_settings,
                warnings,
            )
        return sanitized, warnings

    async def _preflight_smoke_heavy_agents(
        self, mode: str, agents: list[AgentSpec], cli_settings: dict[str, Any]
    ) -> tuple[list[AgentSpec], list[str], list[dict[str, str]]]:
        if not should_run_heavy_smoke(mode, agents):
            return agents, [], []
        sanitized = list(agents)
        warnings: list[str] = []
        failures: list[dict[str, str]] = []
        seen: set[tuple[str, str]] = set()
        for agent in sanitized:
            backend = (agent.backend or "").strip()
            if backend not in HEAVY_BACKENDS:
                continue
            resolved = (agent.model or "").strip()
            if not resolved:
                cfg_key = BACKEND_CONFIG_KEYS.get(backend, "")
                resolved = str(cli_settings.get(cfg_key, "") or "").strip()
            key = (backend, resolved)
            if key in seen:
                continue
            seen.add(key)
            smoke_agent = AgentSpec(
                id=f"smoke-{backend}",
                name=f"Smoke {backend}",
                backend=backend,
                role="validator",
                model=resolved,
                timeout=smoke_timeout(backend),
            )
            smoke_prompt = build_smoke_prompt(backend, resolved)
            output, meta = await self._execute_agent_with_timeout(
                smoke_agent, smoke_prompt, cli_settings, retries=1
            )
            if not is_error_meta(meta):
                if meta.get("used_fallback_model") and resolved:
                    warnings.append(
                        f"Preflight smoke: backend '{backend}' rejected model '{resolved}'; run will use backend default model."
                    )
                    cfg_key = BACKEND_CONFIG_KEYS.get(backend, "")
                    if str(cli_settings.get(cfg_key, "") or "").strip() == resolved:
                        cli_settings[cfg_key] = ""
                    sanitized = [
                        replace(a, model="")
                        if a.backend == backend and (a.model or "").strip() == resolved
                        else a
                        for a in sanitized
                    ]
                continue
            failure_kind = str(meta.get("error_kind", "runtime") or "runtime")
            failure_msg = (
                str(meta.get("error_message", "") or "").strip()
                or str(output or "").strip()
            )
            if failure_kind == "invalid_model" and resolved:
                cfg_key = BACKEND_CONFIG_KEYS.get(backend, "")
                if str(cli_settings.get(cfg_key, "") or "").strip() == resolved:
                    cli_settings[cfg_key] = ""
                sanitized = [
                    replace(a, model="")
                    if a.backend == backend and (a.model or "").strip() == resolved
                    else a
                    for a in sanitized
                ]
                warnings.append(
                    f"Preflight smoke: backend '{backend}' reported invalid model '{resolved}'; retrying with backend default model."
                )
                retry_agent = replace(smoke_agent, model="")
                retry_out, retry_meta = await self._execute_agent_with_timeout(
                    retry_agent, smoke_prompt, cli_settings, retries=1
                )
                if not is_error_meta(retry_meta):
                    continue
                failure_kind = str(retry_meta.get("error_kind", "runtime") or "runtime")
                failure_msg = (
                    str(retry_meta.get("error_message", "") or "").strip()
                    or str(retry_out or "").strip()
                    or failure_msg
                )
            failures.append(
                {
                    "agent": f"Preflight smoke ({backend})",
                    "backend": backend,
                    "kind": failure_kind,
                    "message": failure_msg or "smoke check failed",
                }
            )
        return sanitized, warnings, failures
