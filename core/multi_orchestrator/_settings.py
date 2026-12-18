"""SettingsMixin: constructor, settings management, cancel/status, roles, templates."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import yaml

from core.multi_orchestrator._types import (
    DEFAULT_DECOMPOSE_SETTINGS,
    DEFAULT_ROLES,
    AgentSpec,
    default_timeout,
    max_timeout,
)

logger = logging.getLogger(__name__)


class SettingsMixin:
    """Init, settings, cancel, roles — shared state for all mixins."""

    def __init__(
        self,
        router: Any,
        roles_path: str,
        tool_registry: Any | None = None,
        llm_gateway: Any | None = None,
    ):
        from core.cli_tool_proxy import CliToolProxy

        self.router = router
        self.roles_path = roles_path
        self._tool_registry = tool_registry
        self._llm_gateway = llm_gateway
        self._cli_tool_proxy = (
            CliToolProxy(tool_registry=tool_registry) if tool_registry else None
        )
        self._roles = self._load_roles()
        self._decompose_settings = dict(DEFAULT_DECOMPOSE_SETTINGS)
        self._load_decompose_settings()
        self._cancel_events: dict[str, asyncio.Event] = {}
        self._active_runs: dict[str, dict[str, Any]] = {}

    def _load_decompose_settings(self, persisted: dict[str, Any] | None = None) -> None:
        """Load: hardcoded defaults → config.py → persisted DB."""
        base = dict(DEFAULT_DECOMPOSE_SETTINGS)
        try:
            from config import settings as cfg

            _KEYS = {
                "enabled",
                "max_agents",
                "simple_threshold",
                "prefer_light_models",
                "ask_questions",
                "max_rounds",
            }
            for key in _KEYS:
                base[key] = getattr(cfg, f"auto_decompose_{key}", base[key])
        except Exception as e:
            logger.warning("Failed to load decompose settings from config: %s", e)
        if persisted and isinstance(persisted, dict):
            for key, value in persisted.items():
                if key in DEFAULT_DECOMPOSE_SETTINGS:
                    try:
                        base[key] = type(DEFAULT_DECOMPOSE_SETTINGS[key])(value)
                    except (ValueError, TypeError):
                        pass
        self._decompose_settings = base

    def get_decompose_settings(self) -> dict[str, Any]:
        return dict(self._decompose_settings)

    def update_decompose_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        for key, value in updates.items():
            if key in DEFAULT_DECOMPOSE_SETTINGS:
                try:
                    self._decompose_settings[key] = type(
                        DEFAULT_DECOMPOSE_SETTINGS[key]
                    )(value)
                except (ValueError, TypeError):
                    pass
        return dict(self._decompose_settings)

    def _load_roles(self) -> dict[str, str]:
        try:
            with open(self.roles_path, encoding="utf-8") as f:
                roles = (yaml.safe_load(f) or {}).get("roles") or {}
            parsed = {
                str(k): v.strip()
                for k, v in roles.items()
                if isinstance(v, str) and v.strip()
            }
            if parsed:
                return parsed
        except Exception as e:
            logger.warning("Failed to load roles from %s: %s", self.roles_path, e)
        return dict(DEFAULT_ROLES)

    def list_roles(self) -> list[dict[str, str]]:
        return [{"id": rid, "prompt": prompt} for rid, prompt in self._roles.items()]

    # -- Cancel / Status --
    def cancel_run(self, run_id: str) -> bool:
        ev = self._cancel_events.get(run_id)
        if ev:
            ev.set()
            logger.info("Cancel requested for run %s", run_id)
            return True
        return False

    def get_active_runs(self) -> list[dict[str, Any]]:
        return [
            {
                "run_id": rid,
                "mode": info.get("mode", ""),
                "started_at": info.get("started_at", ""),
            }
            for rid, info in self._active_runs.items()
        ]

    def _check_cancelled(self, run_id: str) -> bool:
        ev = self._cancel_events.get(run_id)
        return bool(ev and ev.is_set())

    # -- Templates --
    def get_templates(self) -> list[dict[str, Any]]:
        return [
            {
                "id": "research-api",
                "name": "Research API Agent",
                "backend": "provider_api",
                "role": "analyst",
                "provider": "",
                "model": "",
            },
            {
                "id": "build-api",
                "name": "Build API Agent",
                "backend": "provider_api",
                "role": "builder",
                "provider": "",
                "model": "",
            },
            {
                "id": "claude-cli",
                "name": "Claude Code CLI Agent",
                "backend": "claude_code_cli",
                "role": "architect",
                "provider": "",
                "model": "",
            },
            {
                "id": "codex-cli",
                "name": "Codex CLI Agent",
                "backend": "codex_cli",
                "role": "builder",
                "provider": "",
                "model": "",
            },
            {
                "id": "copilot-cli",
                "name": "Copilot CLI Agent",
                "backend": "copilot_cli",
                "role": "builder",
                "provider": "",
                "model": "",
            },
            {
                "id": "github-cli",
                "name": "GitHub CLI Agent",
                "backend": "github_cli",
                "role": "analyst",
                "provider": "",
                "model": "",
            },
        ]

    # -- Normalize raw dicts → AgentSpec --
    def _normalize_agents(self, agents: list[dict[str, Any]]) -> list[AgentSpec]:
        normalized: list[AgentSpec] = []
        n = len(agents or [])
        for idx, raw in enumerate(agents or []):
            backend = str(raw.get("backend", "provider_api")).strip() or "provider_api"
            role = str(raw.get("role", "analyst")).strip() or "analyst"
            name = str(raw.get("name", "")).strip() or f"Agent {idx + 1}"
            deps = raw.get("depends_on", [])
            deps = [
                int(d)
                for d in (deps if isinstance(deps, list) else [])
                if isinstance(d, (int, float)) and 0 <= int(d) < n and int(d) != idx
            ]
            try:
                priority = max(1, min(5, int(raw.get("priority", 3))))
            except (ValueError, TypeError):
                priority = 3
            timeout_raw = raw.get("timeout")
            try:
                timeout = (
                    default_timeout(backend)
                    if timeout_raw is None
                    or (isinstance(timeout_raw, str) and not timeout_raw.strip())
                    else max(0, int(timeout_raw))
                )
            except (ValueError, TypeError):
                timeout = default_timeout(backend)
            if timeout > 0:
                cap = max_timeout(backend)
                if timeout > cap:
                    logger.warning(
                        "Agent '%s' timeout %ss exceeds limit for %s; capping to %ss.",
                        name,
                        timeout,
                        backend,
                        cap,
                    )
                    timeout = cap
            normalized.append(
                AgentSpec(
                    id=str(raw.get("id") or f"agent-{idx + 1}"),
                    name=name,
                    backend=backend,
                    role=role,
                    provider=str(raw.get("provider", "")).strip(),
                    model=str(raw.get("model", "")).strip(),
                    system_prompt=str(raw.get("system_prompt", "")).strip(),
                    depends_on=deps,
                    priority=priority,
                    timeout=timeout,
                    tier=int(raw.get("tier", 0)),
                )
            )
        return normalized
