"""
Multi-Agent Orchestrator for NEXUS Web UI.

Backends:
- provider_api (native provider/model via NEXUS router)
- claude_code_cli (ClaudeBridge)
- codex_cli (CodexBridge)
- cursor_cli (CursorBridge)

Features:
- DAG-based dependency execution with topological ordering
- Token tracking per agent (input_tokens, output_tokens)
- Configurable per-agent timeout
- Cancel/abort mechanism via asyncio.Event
- Retry on agent failure
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import textwrap
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, AsyncGenerator

import yaml

from core.claude_bridge import ClaudeBridge
from core.codex_bridge import CodexBridge
from core.cursor_bridge import CursorBridge
from core.router import ProviderRouter
from providers.base import Message, TaskType

logger = logging.getLogger(__name__)

_DEFAULT_ROLES = {
    "analyst": (
        "You analyze tasks deeply, identify assumptions, risks, and missing constraints. "
        "Return structured findings and recommendations."
    ),
    "architect": (
        "You design implementation plans and system architecture. "
        "Focus on interfaces, data flow, and migration safety."
    ),
    "builder": (
        "You implement practical solutions. Produce concrete, testable outputs."
    ),
    "reviewer": (
        "You review for bugs, regressions, security risks, and maintainability issues."
    ),
}


@dataclass
class AgentSpec:
    id: str
    name: str
    backend: str
    role: str
    provider: str = ""
    model: str = ""
    system_prompt: str = ""
    depends_on: list[int] = field(default_factory=list)
    priority: int = 3
    timeout: int = 180  # seconds, 0 = no timeout
    tier: int = 0  # 0=auto, 1=strong, 2=medium, 3=weak


class MultiOrchestrator:
    """Runs multi-agent workflows for UI orchestration.

    Features:
    - 4 execution modes: task_chain, pipeline, orchestration, agentic_loop
    - DAG-based dependency scheduling (respects depends_on in all modes)
    - Token tracking (input/output tokens per agent)
    - Cancel/abort via asyncio.Event
    - Per-agent timeout with configurable defaults
    - Retry on failure (configurable retries per agent)
    """

    _HEAVY_BACKENDS = {"claude_code_cli", "codex_cli", "cursor_cli"}
    _DEFAULT_TIMEOUTS = {
        "provider_api": 150,
        "claude_code_cli": 180,
        "codex_cli": 180,
        "cursor_cli": 180,
    }
    _SMOKE_TIMEOUTS = {
        "claude_code_cli": 45,
        "codex_cli": 35,
        "cursor_cli": 35,
    }
    _MAX_TIMEOUTS = {
        "provider_api": 300,
        "claude_code_cli": 240,
        "codex_cli": 180,
        "cursor_cli": 180,
    }
    _CLAUDE_MODEL_ALIASES = {"sonnet", "opus", "haiku"}
    _HEAVY_PROMPT_LIMITS = {
        "claude_code_cli": (8000, 5600, 1800),
        "codex_cli": (4200, 2700, 1000),
        "cursor_cli": (4200, 2700, 1000),
    }
    _HEAVY_PROMPT_LIMITS_AGGRESSIVE = {
        "claude_code_cli": (5200, 3200, 1200),
        "codex_cli": (2200, 1300, 500),
        "cursor_cli": (2200, 1300, 500),
    }

    # Default decomposition settings
    _DEFAULT_DECOMPOSE_SETTINGS = {
        "enabled": True,
        "max_agents": 4,
        "simple_threshold": 3,
        "prefer_light_models": True,
        "ask_questions": True,
        "max_rounds": 3,
    }

    def __init__(self, router: ProviderRouter, roles_path: str):
        self.router = router
        self.roles_path = roles_path
        self._roles = self._load_roles()
        self._decompose_settings = dict(self._DEFAULT_DECOMPOSE_SETTINGS)
        self._load_decompose_settings()
        # Cancel events keyed by run_id
        self._cancel_events: dict[str, asyncio.Event] = {}
        # Track active runs for cancel/status
        self._active_runs: dict[str, dict[str, Any]] = {}

    def _load_decompose_settings(self) -> None:
        """Load decomposition settings from config.py."""
        try:
            from config import settings as cfg

            self._decompose_settings = {
                "enabled": getattr(cfg, "auto_decompose_enabled", True),
                "max_agents": getattr(cfg, "auto_decompose_max_agents", 4),
                "simple_threshold": getattr(cfg, "auto_decompose_simple_threshold", 3),
                "prefer_light_models": getattr(
                    cfg, "auto_decompose_prefer_light_models", True
                ),
                "ask_questions": getattr(cfg, "auto_decompose_ask_questions", True),
                "max_rounds": getattr(cfg, "auto_decompose_max_rounds", 3),
            }
        except Exception as e:
            logger.warning("Failed to load decompose settings from config: %s", e)

    def get_decompose_settings(self) -> dict[str, Any]:
        """Return current decomposition settings."""
        return dict(self._decompose_settings)

    def update_decompose_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        """Update decomposition settings at runtime. Returns updated settings."""
        valid_keys = set(self._DEFAULT_DECOMPOSE_SETTINGS.keys())
        for key, value in updates.items():
            if key in valid_keys:
                default_type = type(self._DEFAULT_DECOMPOSE_SETTINGS[key])
                try:
                    self._decompose_settings[key] = default_type(value)
                except (ValueError, TypeError):
                    pass
        return dict(self._decompose_settings)

    @classmethod
    def _default_timeout_for_backend(cls, backend: str) -> int:
        return int(cls._DEFAULT_TIMEOUTS.get(str(backend or "").strip(), 180))

    @classmethod
    def _smoke_timeout_for_backend(cls, backend: str) -> int:
        return int(cls._SMOKE_TIMEOUTS.get(str(backend or "").strip(), 30))

    @classmethod
    def _max_timeout_for_backend(cls, backend: str) -> int:
        return int(cls._MAX_TIMEOUTS.get(str(backend or "").strip(), 300))

    @classmethod
    def _is_valid_claude_model_id(cls, model_id: str) -> bool:
        mid = str(model_id or "").strip()
        if not mid:
            return True
        if mid in cls._CLAUDE_MODEL_ALIASES:
            return True
        return bool(re.match(r"^claude-[a-z0-9]+(?:-[a-z0-9]+)*$", mid))

    @classmethod
    def _should_run_heavy_smoke(cls, mode: str, agents: list[AgentSpec]) -> bool:
        if len(agents) <= 1:
            return False
        return any(a.backend in cls._HEAVY_BACKENDS for a in agents)

    @staticmethod
    def _build_smoke_prompt(backend: str, model: str) -> str:
        selected_model = model or "default"
        return (
            "Preflight smoke test before a multi-agent orchestration run.\n"
            f"Backend: {backend}\n"
            f"Model: {selected_model}\n\n"
            "Reply in one short line that starts with `SMOKE_OK`."
        )

    @classmethod
    def _compact_prompt_for_heavy_backend(
        cls,
        backend: str,
        prompt: str,
        *,
        aggressive: bool = False,
    ) -> str:
        if backend not in cls._HEAVY_BACKENDS:
            return prompt
        normalized_prompt = (
            str(prompt or "")
            .replace("\r\n", "\n")
            .replace("\r", "\n")
            .replace("\x00", "")
        )
        line_limit = 900 if backend == "claude_code_cli" else 420
        if aggressive:
            line_limit = max(200, line_limit // 2)
        wrapped_lines: list[str] = []
        for line in normalized_prompt.split("\n"):
            if len(line) <= line_limit:
                wrapped_lines.append(line)
                continue
            wrapped_lines.extend(
                textwrap.wrap(
                    line,
                    width=line_limit,
                    break_long_words=True,
                    break_on_hyphens=False,
                    replace_whitespace=False,
                    drop_whitespace=False,
                )
            )
        prompt = "\n".join(wrapped_lines)
        prompt = re.sub(r"\n{4,}", "\n\n\n", prompt)
        if backend == "codex_cli":
            # Codex CLI may fail even on medium-sized prompts if there are no stable chunk boundaries.
            chunk_limit = 900 if not aggressive else 420
            chunks: list[str] = []
            current_lines: list[str] = []
            current_len = 0
            for raw_line in prompt.split("\n"):
                line = raw_line.rstrip()
                if len(line) > chunk_limit:
                    if current_lines:
                        merged = "\n".join(current_lines).strip()
                        if merged:
                            chunks.append(merged)
                        current_lines = []
                        current_len = 0
                    for start in range(0, len(line), chunk_limit):
                        part = line[start : start + chunk_limit].strip()
                        if part:
                            chunks.append(part)
                    continue

                next_len = (
                    len(line) if not current_lines else current_len + 1 + len(line)
                )
                if current_lines and next_len > chunk_limit:
                    merged = "\n".join(current_lines).strip()
                    if merged:
                        chunks.append(merged)
                    current_lines = [line]
                    current_len = len(line)
                    continue

                current_lines.append(line)
                current_len = next_len

            if current_lines:
                merged = "\n".join(current_lines).strip()
                if merged:
                    chunks.append(merged)
            if chunks:
                prompt = "\n\n---\n\n".join(chunks)
        limits = (
            cls._HEAVY_PROMPT_LIMITS_AGGRESSIVE
            if aggressive
            else cls._HEAVY_PROMPT_LIMITS
        )
        max_chars, head_chars, tail_chars = limits.get(backend, (8000, 5600, 1800))
        if len(prompt) <= max_chars:
            return prompt
        head = prompt[:head_chars].rstrip()
        tail = prompt[-tail_chars:].lstrip()
        removed = len(prompt) - len(head) - len(tail)
        preface = (
            "Prompt was aggressively compacted after backend overflow.\n"
            if aggressive
            else "Prompt was compacted to avoid CLI chunk overflow.\n"
        )
        return (
            preface
            + "Keep the goal and dependencies consistent with the provided context.\n\n"
            f"{head}\n\n"
            f"[... {max(removed, 0)} chars omitted by orchestrator ...]\n\n"
            f"{tail}"
        )

    def _load_roles(self) -> dict[str, str]:
        try:
            with open(self.roles_path, encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            roles = data.get("roles") or {}
            parsed: dict[str, str] = {}
            for key, value in roles.items():
                if isinstance(value, str) and value.strip():
                    parsed[str(key)] = value.strip()
            if parsed:
                return parsed
        except Exception as e:
            logger.warning(
                "Failed to load orchestrator roles from %s: %s", self.roles_path, e
            )
        return dict(_DEFAULT_ROLES)

    def list_roles(self) -> list[dict[str, str]]:
        return [{"id": rid, "prompt": prompt} for rid, prompt in self._roles.items()]

    # ── Cancel / Abort ──────────────────────────────────────────────

    def cancel_run(self, run_id: str) -> bool:
        """Signal cancellation for a running orchestration. Returns True if the run was found."""
        ev = self._cancel_events.get(run_id)
        if ev:
            ev.set()
            logger.info("Cancel requested for run %s", run_id)
            return True
        return False

    def get_active_runs(self) -> list[dict[str, Any]]:
        """Return list of currently active run summaries."""
        return [
            {
                "run_id": rid,
                "mode": info.get("mode", ""),
                "started_at": info.get("started_at", ""),
            }
            for rid, info in self._active_runs.items()
        ]

    def _check_cancelled(self, run_id: str) -> bool:
        """Return True if the run has been cancelled."""
        ev = self._cancel_events.get(run_id)
        return bool(ev and ev.is_set())

    # ── DAG Helpers ──────────────────────────────────────────────────

    @staticmethod
    def _topological_sort(agents: list[AgentSpec]) -> list[list[int]]:
        """Compute execution layers from agent dependencies (Kahn's algorithm).

        Returns a list of layers, where each layer is a list of agent indices
        that can run in parallel. Agents in layer N+1 depend on agents in layers 0..N.
        """
        n = len(agents)
        in_degree = [0] * n
        adj: dict[int, list[int]] = defaultdict(list)
        for i, a in enumerate(agents):
            for dep in a.depends_on:
                if 0 <= dep < n and dep != i:
                    adj[dep].append(i)
                    in_degree[i] += 1

        layers: list[list[int]] = []
        queue = [i for i in range(n) if in_degree[i] == 0]
        visited = set()

        while queue:
            layers.append(sorted(queue))
            next_queue = []
            for node in queue:
                visited.add(node)
                for neighbor in adj[node]:
                    in_degree[neighbor] -= 1
                    if in_degree[neighbor] == 0:
                        next_queue.append(neighbor)
            queue = next_queue

        # Handle cycles: add remaining nodes as final layer
        remaining = [i for i in range(n) if i not in visited]
        if remaining:
            layers.append(remaining)

        return layers

    @staticmethod
    def _compute_dag_info(agents: list[AgentSpec]) -> dict[str, Any]:
        """Return DAG metadata for frontend visualization."""
        n = len(agents)
        edges: list[dict[str, int]] = []
        for i, a in enumerate(agents):
            for dep in a.depends_on:
                if 0 <= dep < n:
                    edges.append({"from": dep, "to": i})
        layers = MultiOrchestrator._topological_sort(agents)
        layer_map: dict[int, int] = {}
        for layer_idx, layer in enumerate(layers):
            for agent_idx in layer:
                layer_map[agent_idx] = layer_idx
        return {
            "edges": edges,
            "layers": layers,
            "layer_map": layer_map,
            "total_layers": len(layers),
        }

    @staticmethod
    def _is_error_meta(meta: dict[str, Any] | None) -> bool:
        provider = str((meta or {}).get("provider", "")).strip().lower()
        return provider == "error"

    @staticmethod
    def _classify_error_message(message: str) -> str:
        text = (message or "").lower()
        if any(
            token in text
            for token in (
                "model_not_found",
                "invalid_model",
                "invalid model",
                "invalid model id",
                "unknown model",
                "unsupported model",
            )
        ):
            return "invalid_model"
        if any(
            token in text
            for token in (
                "separator is not found",
                "separator is found",
                "chunk exceed",
                "chunk is longer than limit",
                "longer than limit",
                "context length",
                "prompt is too long",
                "too large",
            )
        ):
            return "prompt_overflow"
        if "timed out" in text or "timeout" in text:
            return "timeout"
        if any(
            token in text
            for token in (
                "no available provider",
                "cli not found",
                "not found in path",
                "connection error",
            )
        ):
            return "infra_unavailable"
        return "runtime"

    @staticmethod
    def _collect_provider_models(provider: Any) -> set[str]:
        models: set[str] = set()
        for attr in ("MODEL_CHAINS", "MODEL_CHAINS_LIGHT"):
            chains = getattr(provider, attr, {}) or {}
            if not isinstance(chains, dict):
                continue
            for _, chain in chains.items():
                if not isinstance(chain, list):
                    continue
                for model in chain:
                    model_id = str(model or "").strip()
                    if model_id:
                        models.add(model_id)
        return models

    @staticmethod
    def _build_failure_entry(
        agent: AgentSpec, meta: dict[str, Any], output: str
    ) -> dict[str, str]:
        raw_message = str(meta.get("error_message", "") or "").strip()
        if not raw_message:
            raw_message = str(output or "").strip()
        if raw_message.startswith("[ERROR:") and raw_message.endswith("]"):
            raw_message = raw_message[7:-1].strip()
        if not raw_message:
            raw_message = "unknown failure"
        kind = str(meta.get("error_kind", "") or "").strip() or "runtime"
        return {
            "agent": agent.name,
            "backend": agent.backend,
            "kind": kind,
            "message": raw_message,
        }

    async def _save_error(
        self,
        run_id: str,
        failure: dict[str, str],
        model: str = "",
    ) -> None:
        try:
            from memory.db import get_connection

            db = await get_connection()
            try:
                await db.execute(
                    "INSERT INTO orchestrator_errors "
                    "(run_id, agent_name, backend, model, error_kind, error_message) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        run_id,
                        failure.get("agent", ""),
                        failure.get("backend", ""),
                        model,
                        failure.get("kind", "runtime"),
                        failure.get("message", ""),
                    ),
                )
                await db.commit()
            finally:
                await db.close()
        except Exception as e:
            logger.warning("_save_error: failed to persist error: %s", e)

    async def _analyze_errors(
        self, run_id: str, failures: list[dict[str, str]]
    ) -> None:
        if not failures:
            return
        try:
            route = self.router.select_provider(
                TaskType.CHAT, prefer_light=True, needs_tools=False
            )
            if not route:
                logger.warning(
                    "_analyze_errors: no provider available, skipping analysis"
                )
                return
            provider, model = route
            errors_text = "\n".join(
                f"- {f.get('agent')} [{f.get('backend')}] {f.get('kind')}: {f.get('message')}"
                for f in failures[:10]
            )
            messages = [
                Message(
                    role="user",
                    content=(
                        f"Analyze these orchestration errors and suggest fixes in 2-3 sentences:\n{errors_text}"
                    ),
                )
            ]
            result = await provider.complete(messages=messages, model=model, tools=None)
            analysis = (result.content or "").strip()
            if not analysis:
                return
            from memory.db import get_connection

            db = await get_connection()
            try:
                await db.execute(
                    "UPDATE orchestrator_errors SET llm_analysis = ? WHERE run_id = ?",
                    (analysis, run_id),
                )
                await db.commit()
            finally:
                await db.close()
        except Exception as e:
            logger.warning("_analyze_errors: LLM analysis failed: %s", e)

    @staticmethod
    def _build_failure_report(goal: str, failures: list[dict[str, str]]) -> str:
        lines = [
            "Run failed: no agent produced a successful output.",
            "",
            "Goal:",
            goal.strip() or "(empty goal)",
            "",
            "Observed failures:",
        ]
        if failures:
            for idx, failure in enumerate(failures[:12], start=1):
                agent = failure.get("agent", "Agent")
                backend = failure.get("backend", "unknown")
                kind = failure.get("kind", "runtime")
                message = failure.get("message", "unknown failure")
                lines.append(f"{idx}. {agent} [{backend}] {kind}: {message}")
            if len(failures) > 12:
                lines.append(f"... and {len(failures) - 12} more failures.")
        else:
            lines.append("1. No detailed failure payload was captured.")

        lines.extend(
            [
                "",
                "Immediate recovery actions:",
                "1. Validate model IDs for each backend before full orchestration run.",
                "2. Run a 1-agent smoke task (same backend/model) before running a large graph.",
                "3. Lower per-agent timeout or split heavy tasks into smaller stages.",
            ]
        )
        return "\n".join(lines).strip()

    @staticmethod
    def _build_codex_emergency_prompt(prompt: str) -> str:
        text = str(prompt or "").strip()
        if not text:
            return "Goal:\nProvide a concise actionable answer."
        head = text[:900].strip()
        tail = text[-300:].strip() if len(text) > 1200 else ""
        parts = [
            "Prompt was emergency-compacted after repeated Codex chunk overflow.",
            "Keep output concise and actionable.",
            "",
            head,
        ]
        if tail:
            parts.extend(
                [
                    "",
                    "[... context omitted due backend limits ...]",
                    "",
                    tail,
                ]
            )
        return "\n".join(parts).strip()

    async def _preflight_sanitize_agents(
        self,
        agents: list[AgentSpec],
        cli_settings: dict[str, Any],
    ) -> tuple[list[AgentSpec], list[str]]:
        """Sanitize agent specs before execution and emit warnings for risky config."""
        sanitized = list(agents)
        warnings: list[str] = []

        for idx, agent in enumerate(sanitized):
            if agent.backend != "provider_api":
                continue

            if agent.model and not agent.provider:
                warnings.append(
                    f"Preflight: agent '{agent.name}' specified model '{agent.model}' without provider; "
                    "model override removed and router default will be used."
                )
                sanitized[idx] = replace(agent, model="")
                agent = sanitized[idx]

            if agent.provider and agent.provider not in self.router.providers:
                warnings.append(
                    f"Preflight: agent '{agent.name}' references unknown provider '{agent.provider}'; "
                    "provider/model overrides removed."
                )
                sanitized[idx] = replace(agent, provider="", model="")
                continue

            if agent.provider and agent.model:
                provider = self.router.providers.get(agent.provider)
                declared_models = (
                    self._collect_provider_models(provider) if provider else set()
                )
                if declared_models and agent.model not in declared_models:
                    warnings.append(
                        f"Preflight: agent '{agent.name}' requested model '{agent.model}' not present in "
                        f"provider '{agent.provider}' chains; model override removed."
                    )
                    sanitized[idx] = replace(agent, model="")

        claude_agent_indices = [
            i for i, a in enumerate(sanitized) if a.backend == "claude_code_cli"
        ]
        if claude_agent_indices:
            default_claude_model = str(
                cli_settings.get("claude_model", "") or ""
            ).strip()
            if default_claude_model and not self._is_valid_claude_model_id(
                default_claude_model
            ):
                cli_settings["claude_model"] = ""
                warnings.append(
                    f"Preflight: default Claude model '{default_claude_model}' has invalid format; "
                    "falling back to Claude CLI default model."
                )
            for idx in claude_agent_indices:
                requested = str(sanitized[idx].model or "").strip()
                if requested and not self._is_valid_claude_model_id(requested):
                    warnings.append(
                        f"Preflight: agent '{sanitized[idx].name}' requested invalid Claude model id "
                        f"'{requested}'; model override removed."
                    )
                    sanitized[idx] = replace(sanitized[idx], model="")

        codex_agent_indices = [
            i for i, a in enumerate(sanitized) if a.backend == "codex_cli"
        ]
        if codex_agent_indices:
            requested_codex_models = {
                str(sanitized[i].model or "").strip()
                for i in codex_agent_indices
                if str(sanitized[i].model or "").strip()
            }
            default_codex_model = str(cli_settings.get("codex_model", "") or "").strip()
            if default_codex_model:
                requested_codex_models.add(default_codex_model)

            if requested_codex_models:
                bridge = CodexBridge(
                    model=default_codex_model,
                    sandbox=str(
                        cli_settings.get("codex_sandbox", "workspace-write")
                        or "workspace-write"
                    ),
                    approval=str(
                        cli_settings.get("codex_approval", "never") or "never"
                    ),
                    working_dir=str(cli_settings.get("codex_working_dir", "") or ""),
                    skip_git_repo_check=True,
                )

                if not bridge.is_available:
                    warnings.append("Preflight: Codex CLI is not available in PATH.")
                else:
                    codex_models_result = await bridge.list_models()
                    if codex_models_result.get("ok"):
                        available_codex_models = {
                            str(item.get("id", "") or "").strip()
                            for item in codex_models_result.get("models", [])
                            if isinstance(item, dict)
                            and str(item.get("id", "") or "").strip()
                        }
                        if available_codex_models:
                            if (
                                default_codex_model
                                and default_codex_model not in available_codex_models
                            ):
                                cli_settings["codex_model"] = ""
                                warnings.append(
                                    f"Preflight: default Codex model '{default_codex_model}' is not available; "
                                    "falling back to Codex CLI default model."
                                )
                            for idx in codex_agent_indices:
                                requested = str(sanitized[idx].model or "").strip()
                                if (
                                    requested
                                    and requested not in available_codex_models
                                ):
                                    warnings.append(
                                        f"Preflight: agent '{sanitized[idx].name}' requested unavailable Codex model "
                                        f"'{requested}'; model override removed."
                                    )
                                    sanitized[idx] = replace(sanitized[idx], model="")
                    else:
                        warnings.append(
                            f"Preflight: Codex model validation skipped ({codex_models_result.get('error', 'unknown error')})."
                        )

        cursor_agent_indices = [
            i for i, a in enumerate(sanitized) if a.backend == "cursor_cli"
        ]
        if cursor_agent_indices:
            requested_cursor_models = {
                str(sanitized[i].model or "").strip()
                for i in cursor_agent_indices
                if str(sanitized[i].model or "").strip()
            }
            default_cursor_model = str(
                cli_settings.get("cursor_model", "") or ""
            ).strip()
            if default_cursor_model:
                requested_cursor_models.add(default_cursor_model)

            if requested_cursor_models:
                bridge = CursorBridge(
                    model=default_cursor_model,
                    cmd=str(cli_settings.get("cursor_cmd", "") or "agent"),
                    print_mode=bool(cli_settings.get("cursor_print_mode", True)),
                    working_dir=str(cli_settings.get("cursor_working_dir", "") or ""),
                )
                if not bridge.is_available:
                    warnings.append("Preflight: Cursor CLI is not available in PATH.")
                else:
                    cursor_models_result = await bridge.list_models()
                    if cursor_models_result.get("ok"):
                        available_cursor_models = {
                            str(item.get("id", "") or "").strip()
                            for item in cursor_models_result.get("models", [])
                            if isinstance(item, dict)
                            and str(item.get("id", "") or "").strip()
                        }
                        if available_cursor_models:
                            if (
                                default_cursor_model
                                and default_cursor_model not in available_cursor_models
                            ):
                                cli_settings["cursor_model"] = ""
                                warnings.append(
                                    f"Preflight: default Cursor model '{default_cursor_model}' is not available; "
                                    "falling back to Cursor CLI default model."
                                )
                            for idx in cursor_agent_indices:
                                requested = str(sanitized[idx].model or "").strip()
                                if (
                                    requested
                                    and requested not in available_cursor_models
                                ):
                                    warnings.append(
                                        f"Preflight: agent '{sanitized[idx].name}' requested unavailable Cursor model "
                                        f"'{requested}'; model override removed."
                                    )
                                    sanitized[idx] = replace(sanitized[idx], model="")
                    else:
                        warnings.append(
                            f"Preflight: Cursor model validation skipped ({cursor_models_result.get('error', 'unknown error')})."
                        )

        return sanitized, warnings

    async def _preflight_smoke_heavy_agents(
        self,
        mode: str,
        agents: list[AgentSpec],
        cli_settings: dict[str, Any],
    ) -> tuple[list[AgentSpec], list[str], list[dict[str, str]]]:
        """Run a tiny backend/model smoke-check for heavy CLI agents before large runs."""
        if not self._should_run_heavy_smoke(mode, agents):
            return agents, [], []

        sanitized = list(agents)
        warnings: list[str] = []
        failures: list[dict[str, str]] = []
        seen_targets: set[tuple[str, str]] = set()

        for agent in sanitized:
            backend = str(agent.backend or "").strip()
            if backend not in self._HEAVY_BACKENDS:
                continue
            resolved_model = str(agent.model or "").strip()
            if not resolved_model:
                cfg_key = {
                    "claude_code_cli": "claude_model",
                    "codex_cli": "codex_model",
                    "cursor_cli": "cursor_model",
                }.get(backend, "")
                resolved_model = str(cli_settings.get(cfg_key, "") or "").strip()
            key = (backend, resolved_model)
            if key in seen_targets:
                continue
            seen_targets.add(key)

            smoke_agent = AgentSpec(
                id=f"smoke-{backend}",
                name=f"Smoke {backend}",
                backend=backend,
                role="validator",
                model=resolved_model,
                timeout=self._smoke_timeout_for_backend(backend),
            )
            smoke_prompt = self._build_smoke_prompt(backend, resolved_model)
            output, meta = await self._execute_agent_with_timeout(
                smoke_agent, smoke_prompt, cli_settings, retries=1
            )

            if not self._is_error_meta(meta):
                if meta.get("used_fallback_model") and resolved_model:
                    warnings.append(
                        f"Preflight smoke: backend '{backend}' rejected model '{resolved_model}'; "
                        "run will use backend default model."
                    )
                    cfg_key = {
                        "claude_code_cli": "claude_model",
                        "codex_cli": "codex_model",
                        "cursor_cli": "cursor_model",
                    }.get(backend, "")
                    if (
                        str(cli_settings.get(cfg_key, "") or "").strip()
                        == resolved_model
                    ):
                        cli_settings[cfg_key] = ""
                    sanitized = [
                        replace(a, model="")
                        if a.backend == backend
                        and str(a.model or "").strip() == resolved_model
                        else a
                        for a in sanitized
                    ]
                continue

            failure_kind = str(meta.get("error_kind", "runtime") or "runtime")
            failure_message = (
                str(meta.get("error_message", "") or "").strip()
                or str(output or "").strip()
            )
            if failure_kind == "invalid_model" and resolved_model:
                cfg_key = {
                    "claude_code_cli": "claude_model",
                    "codex_cli": "codex_model",
                    "cursor_cli": "cursor_model",
                }.get(backend, "")
                if str(cli_settings.get(cfg_key, "") or "").strip() == resolved_model:
                    cli_settings[cfg_key] = ""
                sanitized = [
                    replace(a, model="")
                    if a.backend == backend
                    and str(a.model or "").strip() == resolved_model
                    else a
                    for a in sanitized
                ]
                warnings.append(
                    f"Preflight smoke: backend '{backend}' reported invalid model '{resolved_model}'; "
                    "retrying with backend default model."
                )
                retry_agent = replace(smoke_agent, model="")
                retry_output, retry_meta = await self._execute_agent_with_timeout(
                    retry_agent, smoke_prompt, cli_settings, retries=1
                )
                if not self._is_error_meta(retry_meta):
                    continue
                failure_kind = str(retry_meta.get("error_kind", "runtime") or "runtime")
                failure_message = (
                    str(retry_meta.get("error_message", "") or "").strip()
                    or str(retry_output or "").strip()
                    or failure_message
                )

            failures.append(
                {
                    "agent": f"Preflight smoke ({backend})",
                    "backend": backend,
                    "kind": failure_kind,
                    "message": failure_message or "smoke check failed",
                }
            )

        return sanitized, warnings, failures

    def recommend_mode(self, goal: str) -> dict[str, str]:
        """Recommend the best orchestration mode for a given goal.

        Returns {"mode": "...", "reason": "...", "emoji": "..."}.
        """
        text = goal.lower().strip()
        if not text:
            return {
                "mode": "task_chain",
                "reason": "Default for empty goals",
                "emoji": "🔗",
            }

        # ── agentic loop: iterative refinement keywords ──
        loop_kw = [
            "доведи до",
            "улучш",
            "оптимизируй",
            "рефактор",
            "polish",
            "iterate",
            "refine",
            "review and fix",
            "проверь и исправь",
            "пока не",
            "until",
            "добейся",
            "идеал",
            "perfect",
            "напиши и проверь",
            "write and review",
            "fix until",
        ]
        if any(k in text for k in loop_kw):
            return {
                "mode": "agentic_loop",
                "reason": "Iterative refinement — Architect plans, Worker executes, Critic reviews in a loop",
                "emoji": "🔄",
            }

        # ── orchestration: parallel / independent tasks ──
        orch_kw = [
            " и ",
            " and ",
            "одновременно",
            "параллельно",
            "parallel",
            "simultaneously",
            "каждый",
            "each",
            "compare",
            "сравни",
            "разные подходы",
            "different approach",
            "с разных сторон",
        ]
        # require conjunction + multiple action hints
        conj_found = any(k in text for k in orch_kw)
        action_verbs = [
            "анализ",
            "проверь",
            "найди",
            "напиши",
            "сделай",
            "analyze",
            "check",
            "find",
            "write",
            "build",
            "test",
            "исследуй",
            "review",
            "scan",
            "search",
        ]
        verb_count = sum(1 for v in action_verbs if v in text)
        if conj_found and verb_count >= 2:
            return {
                "mode": "orchestration",
                "reason": "Independent subtasks in parallel — results synthesized at the end",
                "emoji": "🎭",
            }

        # ── pipeline: staged with cumulative context ──
        pipe_kw = [
            "на основе",
            "based on",
            "с учётом",
            "учитывая",
            "этап",
            "stage",
            "phase",
            "фаза",
            "шаг за шагом",
            "step by step",
            "исследуй.*спроектируй",
            "research.*design",
            "сначала изучи",
            "first analyze",
            "then implement",
            "потом реализуй",
            "и на основе",
        ]
        if any(k in text for k in pipe_kw):
            return {
                "mode": "pipeline",
                "reason": "Multi-stage pipeline — each stage sees all previous results",
                "emoji": "🏭",
            }

        # ── task chain: sequential steps ──
        chain_kw = [
            "потом",
            "затем",
            "после этого",
            "далее",
            "then",
            "→",
            "->",
            "сначала",
            "first",
            "next",
            "finally",
            "1.",
            "2.",
            "3.",
        ]
        if any(k in text for k in chain_kw):
            return {
                "mode": "task_chain",
                "reason": "Sequential chain — each agent passes output to the next",
                "emoji": "🔗",
            }

        # ── fallback: task_chain for simple tasks, orchestration for complex ──
        if len(text.split()) > 30 or verb_count >= 2:
            return {
                "mode": "orchestration",
                "reason": "Complex task — parallel agents with synthesis",
                "emoji": "🎭",
            }

        return {
            "mode": "task_chain",
            "reason": "Simple sequential execution",
            "emoji": "🔗",
        }

    # ── Smart Auto-Decomposition ──────────────────────────────────────

    _DECOMPOSE_SYSTEM_TEMPLATE = (
        "You are an expert AI orchestration planner. "
        "Your task is to analyze a user goal and produce the optimal multi-agent execution plan.\n\n"
        "Available backends:\n"
        "- provider_api: Fast LLM via API ({providers}). Best for analysis, planning, coding, review.\n"
        "- claude_code_cli: Claude Code CLI with file/shell access. Best for complex coding, architecture, file editing.\n"
        "- codex_cli: Codex CLI with sandbox execution. Best for code generation and execution in sandbox.\n\n"
        "- cursor_cli: Cursor CLI agent (non-interactive). Best for quick coding tasks via Cursor CLI.\n\n"
        "Available roles: {roles}\n\n"
        "Available modes:\n"
        "- task_chain: Sequential — each agent passes output to the next. Good for 2-4 step linear tasks.\n"
        "- pipeline: Staged — each stage sees ALL previous results cumulatively. For research→design→build flows.\n"
        "- orchestration: Parallel — agents work simultaneously, results synthesized. For independent subtasks that merge.\n"
        "- agentic_loop: Iterative — Planner→Worker→Critic loop until quality threshold met. For iterative refinement.\n\n"
        "Model tiers (set 'tier' per agent):\n"
        "- tier 1 (strong): coding, architecture, creative synthesis, complex analysis. Use for: code writing, design.\n"
        "- tier 2 (medium): structured tasks, comparison, summarization. Use for: research, review, testing.\n"
        "- tier 3 (weak): simple lookups, no coding, no tools. Use for: basic search, read, simple analysis.\n\n"
        "RULES:\n"
        "1. Create 2-6 agents depending on task complexity.\n"
        "2. Choose the mode that best fits the task structure.\n"
        "3. For agentic_loop, ALWAYS create exactly 3 agents: planner, worker, critic.\n"
        "4. Use claude_code_cli, codex_cli, or cursor_cli for agents that need to modify files or run commands.\n"
        "5. Use provider_api for analysis, research, planning, review tasks.\n"
        "6. Give each agent a descriptive Russian name.\n"
        "7. Set max_rounds 1-5 for agentic_loop (higher=more refine iterations).\n"
        "8. Provide a brief system_prompt in Russian for each agent explaining its specific sub-task.\n"
        "9. You can optionally set 'provider' and 'model' for provider_api agents if specific provider is needed.\n"
        "10. Add 'depends_on' array with agent indices (0-based) for agents that depend on others' output.\n"
        "11. Add 'priority' (1-5, higher=more important) for each agent.\n"
        "12. Estimate 'complexity' (1-10) for the overall task.\n"
        "13. For simple tasks (complexity 1-3), create ONLY 1 agent. Do not over-decompose.\n"
        "14. Set 'tier' (1-3) for each agent based on the subtask: coding/creative=1, research/review=2, search/lookup=3.\n\n"
        "Return ONLY valid JSON (no markdown, no comments) with this exact structure:\n"
        '{{"mode":"...","max_rounds":3,"complexity":5,'
        '"reasoning":"why this decomposition (in Russian)",'
        '"agents":[{{"name":"...","backend":"...","role":"...","system_prompt":"...",'
        '"provider":"","model":"","depends_on":[],"priority":3,"tier":2}}]}}'
    )

    def _build_decompose_system(self) -> str:
        """Build the decompose system prompt with dynamic provider/role info."""
        provider_names = (
            sorted(self.router.providers.keys())
            if self.router.providers
            else ["нет провайдеров"]
        )
        role_names = sorted(self._roles.keys())
        return self._DECOMPOSE_SYSTEM_TEMPLATE.format(
            providers=", ".join(provider_names),
            roles=", ".join(role_names),
        )

    def estimate_complexity(self, goal: str) -> dict[str, Any]:
        """Estimate task complexity from text analysis.

        Returns {"score": 1-10, "factors": [...], "suggested_agents": N}.
        """
        text = goal.lower()
        score = 1
        factors: list[str] = []

        # Length-based complexity
        word_count = len(text.split())
        if word_count > 100:
            score += 2
            factors.append(f"длинное описание ({word_count} слов)")
        elif word_count > 40:
            score += 1
            factors.append(f"среднее описание ({word_count} слов)")

        # Multi-domain detection
        domains = {
            "frontend": (
                "frontend",
                "ui",
                "css",
                "html",
                "react",
                "vue",
                "интерфейс",
                "компонент",
            ),
            "backend": ("backend", "api", "server", "сервер", "эндпоинт", "маршрут"),
            "database": (
                "database",
                "db",
                "sql",
                "миграция",
                "таблица",
                "модель данных",
            ),
            "testing": ("test", "тест", "coverage", "e2e", "unit", "integration"),
            "devops": ("deploy", "docker", "ci", "cd", "деплой", "инфра"),
            "security": ("security", "auth", "безопасность", "аутент", "авториз"),
            "analysis": ("анализ", "исследуй", "research", "audit", "аудит"),
            "design": ("архитектур", "дизайн", "design", "спроектируй", "структур"),
        }
        active_domains = []
        for domain, keywords in domains.items():
            if any(k in text for k in keywords):
                active_domains.append(domain)
        if len(active_domains) > 2:
            score += 2
            factors.append(f"мульти-домен: {', '.join(active_domains)}")
        elif len(active_domains) > 1:
            score += 1
            factors.append(f"два домена: {', '.join(active_domains)}")

        # Iterative/quality requirements
        quality_kw = (
            "идеал",
            "perfect",
            "polish",
            "рефактор",
            "refactor",
            "оптимизируй",
            "улучш",
            "iterate",
            "пока не",
            "until",
        )
        if any(k in text for k in quality_kw):
            score += 1
            factors.append("итеративное улучшение")

        # File modification requirements
        file_kw = (
            "файл",
            "file",
            "создай",
            "create",
            "напиши",
            "write",
            "измени",
            "modify",
            "добавь",
            "add",
            ".py",
            ".js",
            ".ts",
            ".css",
        )
        if any(k in text for k in file_kw):
            score += 1
            factors.append("модификация файлов")

        # Multiple explicit tasks (numbered or comma-separated)
        if re.search(r"\d\.\s", goal):
            task_count = len(re.findall(r"\d\.\s", goal))
            score += min(task_count, 3)
            factors.append(f"{task_count} явных подзадач")

        score = max(1, min(10, score))
        suggested_agents = max(2, min(6, score // 2 + 1))

        return {
            "score": score,
            "factors": factors,
            "domains": active_domains,
            "suggested_agents": suggested_agents,
        }

    async def check_clarification(self, goal: str) -> dict[str, Any]:
        """Run a lightweight preflight LLM check to determine if the goal needs clarification.

        Returns: {needs_clarification: bool, questions: list[str], proceed: bool}
        If needs_clarification=False or proceed=True, caller should skip to decompose.
        """
        if not goal.strip():
            return {"needs_clarification": False, "questions": [], "proceed": True}

        # Skip if ask_questions is disabled in settings
        if not self._decompose_settings.get("ask_questions", True):
            return {"needs_clarification": False, "questions": [], "proceed": True}

        route = self.router.select_provider(
            TaskType.CHAT, prefer_light=True, needs_tools=False
        )
        if not route:
            logger.warning("check_clarification: no provider available, skipping")
            return {"needs_clarification": False, "questions": [], "proceed": True}

        provider, model = route
        prompt = (
            "You are a pre-flight orchestration assistant. Analyze the user's goal and decide "
            "if clarification is needed before decomposing it into a multi-agent workflow.\n\n"
            f"GOAL: {goal}\n\n"
            "Return JSON only — no markdown fences, no extra text:\n"
            '{"needs_clarification": <true|false>, "questions": ["<q1>", "<q2>"], "proceed": <true|false>}\n\n'
            "Rules:\n"
            "- needs_clarification=true only if the goal is genuinely ambiguous (missing critical info)\n"
            "- proceed=true if the task is clear enough to proceed without questions\n"
            "- questions must be short and specific (max 3)\n"
            "- If proceed=true, set needs_clarification=false and questions=[]"
        )
        messages = [Message(role="user", content=prompt)]
        try:
            result = await provider.complete(messages=messages, model=model, tools=None)
            text = (result.content or "").strip()
            json_match = re.search(r"\{[\s\S]*\}", text)
            if not json_match:
                return {"needs_clarification": False, "questions": [], "proceed": True}
            parsed = json.loads(json_match.group())
            return {
                "needs_clarification": bool(parsed.get("needs_clarification", False)),
                "questions": [str(q) for q in (parsed.get("questions") or [])[:3]],
                "proceed": bool(parsed.get("proceed", True)),
            }
        except Exception as e:
            logger.warning("check_clarification LLM call failed: %s", e)
            return {"needs_clarification": False, "questions": [], "proceed": True}

    async def auto_decompose(self, goal: str) -> dict[str, Any]:
        """Use an LLM to intelligently decompose a goal into agents and mode.

        Returns a dict with: mode, max_rounds, reasoning, agents[], complexity.
        Respects self._decompose_settings for thresholds, limits, and toggles.
        """
        if not goal.strip():
            return self._fallback_decompose(goal)

        # If auto-decomposition is disabled, use single-agent fallback
        if not self._decompose_settings.get("enabled", True):
            return self._fallback_decompose(goal)

        # Pre-compute complexity for enriched prompt
        complexity = self.estimate_complexity(goal)

        # Gate: skip LLM decomposition for simple tasks (threshold configurable)
        threshold = self._decompose_settings.get("simple_threshold", 3)
        if complexity["score"] <= threshold:
            text = goal.lower()
            has_code = any(
                k in text
                for k in (
                    "код",
                    "code",
                    "напиши",
                    "реализуй",
                    "implement",
                    "build",
                    "создай",
                    "сделай",
                    "fix",
                    "bug",
                    "refactor",
                    ".py",
                    ".js",
                    ".ts",
                    "frontend",
                    "backend",
                    "api",
                    "компонент",
                )
            )
            role = "builder" if has_code else "analyst"
            return {
                "mode": "task_chain",
                "max_rounds": 1,
                "reasoning": "Простая задача — один агент без декомпозиции",
                "agents": [
                    {
                        "id": "auto_1",
                        "name": "Исполнитель",
                        "backend": "provider_api",
                        "role": role,
                        "provider": "",
                        "model": "",
                        "system_prompt": "",
                        "depends_on": [],
                        "priority": 3,
                        "tier": self._infer_tier_from_role(role),
                    }
                ],
                "complexity": complexity,
                "auto": True,
            }

        route = self.router.select_provider(
            TaskType.REASONING, prefer_light=False, needs_tools=False
        )
        if not route:
            logger.warning("auto_decompose: no provider available, using fallback")
            return self._fallback_decompose(goal)

        provider, model = route
        system_prompt = self._build_decompose_system()
        messages = [
            Message(role="system", content=system_prompt),
            Message(
                role="user",
                content=(
                    f"Analyze this goal and create the optimal multi-agent execution plan.\n\n"
                    f"GOAL:\n{goal}\n\n"
                    f"Complexity analysis: score={complexity['score']}/10, "
                    f"factors={', '.join(complexity['factors']) or 'none'}, "
                    f"domains={', '.join(complexity['domains']) or 'general'}, "
                    f"suggested agents: {complexity['suggested_agents']}\n\n"
                    f"Return JSON only."
                ),
            ),
        ]
        try:
            result = await provider.complete(messages=messages, model=model, tools=None)
            text = (result.content or "").strip()
            # Extract JSON from response (handle markdown fences)
            json_match = re.search(r"\{[\s\S]*\}", text)
            if not json_match:
                logger.warning(
                    "auto_decompose: no JSON in LLM response, using fallback"
                )
                return self._fallback_decompose(goal)
            parsed = json.loads(json_match.group())
            validated = self._validate_decomposition(parsed, goal)
            # Merge complexity info
            validated["complexity"] = complexity
            return validated
        except Exception as e:
            logger.error("auto_decompose LLM call failed: %s", e, exc_info=True)
            return self._fallback_decompose(goal)

    @staticmethod
    def _infer_tier_from_role(role: str) -> int:
        """Infer model tier from agent role. 1=strong, 2=medium, 3=weak."""
        if role in ("builder", "architect", "smart_architect", "debugger"):
            return 1
        if role in (
            "analyst",
            "researcher",
            "reviewer",
            "critic",
            "strategist",
            "creative",
            "planner",
            "validator",
        ):
            return 2
        return 3

    def _validate_decomposition(
        self, data: dict[str, Any], goal: str
    ) -> dict[str, Any]:
        """Validate and sanitize the LLM decomposition output."""
        valid_modes = {"task_chain", "pipeline", "orchestration", "agentic_loop"}
        valid_backends = {
            "provider_api",
            "claude_code_cli",
            "codex_cli",
            "cursor_cli",
        }
        valid_roles = set(self._roles.keys()) | {
            "analyst",
            "strategist",
            "architect",
            "planner",
            "researcher",
            "builder",
            "reviewer",
            "critic",
            "summarizer",
            "creative",
            "validator",
            "smart_architect",
        }
        available_providers = (
            set(self.router.providers.keys()) if self.router.providers else set()
        )

        mode = str(data.get("mode", "task_chain")).strip()
        if mode not in valid_modes:
            mode = "task_chain"

        max_rounds = data.get("max_rounds", 3)
        try:
            max_rounds = max(1, min(10, int(max_rounds)))
        except (ValueError, TypeError):
            max_rounds = 3

        llm_complexity = data.get("complexity", 0)
        try:
            llm_complexity = max(0, min(10, int(llm_complexity)))
        except (ValueError, TypeError):
            llm_complexity = 0

        reasoning = str(data.get("reasoning", "Автоматическая декомпозиция")).strip()

        raw_agents = data.get("agents", [])
        if not isinstance(raw_agents, list) or len(raw_agents) == 0:
            return self._fallback_decompose(goal)

        max_agents = self._decompose_settings.get("max_agents", 4)
        agents = []
        for i, raw in enumerate(raw_agents[:max_agents]):
            if not isinstance(raw, dict):
                continue
            name = str(raw.get("name", f"Агент {i + 1}")).strip() or f"Агент {i + 1}"
            backend = str(raw.get("backend", "provider_api")).strip()
            if backend not in valid_backends:
                backend = "provider_api"
            role = str(raw.get("role", "analyst")).strip()
            if role not in valid_roles:
                role = "analyst"
            system_prompt = str(raw.get("system_prompt", "")).strip()

            # Validate provider/model if specified
            provider = str(raw.get("provider", "")).strip()
            if provider and provider not in available_providers:
                provider = ""
            model = str(raw.get("model", "")).strip()

            # Parse dependencies
            depends_on = raw.get("depends_on", [])
            if not isinstance(depends_on, list):
                depends_on = []
            depends_on = [
                int(d)
                for d in depends_on
                if isinstance(d, (int, float))
                and 0 <= int(d) < min(len(raw_agents), max_agents)
            ]

            # Parse priority
            priority = raw.get("priority", 3)
            try:
                priority = max(1, min(5, int(priority)))
            except (ValueError, TypeError):
                priority = 3

            # Parse tier (1=strong, 2=medium, 3=weak); infer from role if missing
            tier = raw.get("tier", None)
            try:
                tier = max(1, min(3, int(tier))) if tier is not None else None
            except (ValueError, TypeError):
                tier = None
            if tier is None:
                tier = self._infer_tier_from_role(role)

            agents.append(
                {
                    "id": f"auto_{i + 1}",
                    "name": name,
                    "backend": backend,
                    "role": role,
                    "provider": provider,
                    "model": model,
                    "system_prompt": system_prompt,
                    "depends_on": depends_on,
                    "priority": priority,
                    "tier": tier,
                }
            )

        if not agents:
            return self._fallback_decompose(goal)

        # For agentic_loop, ensure exactly 3 agents with correct roles
        if mode == "agentic_loop":
            _loop_defaults = [
                (
                    "Планировщик",
                    "planner",
                    "Создай детальный план действий для достижения цели.",
                    1,
                ),
                (
                    "Исполнитель",
                    "builder",
                    "Реализуй план и предоставь конкретный результат.",
                    1,
                ),
                (
                    "Критик",
                    "critic",
                    "Оцени качество результата и укажи что нужно доработать.",
                    2,
                ),
            ]
            if len(agents) < 3:
                while len(agents) < 3:
                    idx = len(agents)
                    name, role, sp, tier = _loop_defaults[idx]
                    agents.append(
                        {
                            "id": f"auto_{idx + 1}",
                            "name": name,
                            "backend": "provider_api",
                            "role": role,
                            "provider": "",
                            "model": "",
                            "system_prompt": sp,
                            "depends_on": [idx - 1] if idx > 0 else [],
                            "priority": 3,
                            "tier": tier,
                        }
                    )
            elif len(agents) > 3:
                agents = agents[:3]

        # Post-validation: trim over-decomposed plans for simple tasks
        # Never trim agentic_loop — it requires exactly 3 agents (planner/worker/critic)
        if mode != "agentic_loop" and llm_complexity <= 3 and len(agents) > 2:
            agents = agents[:1]

        # Fix dependency indices that are out of range after trimming
        agent_count = len(agents)
        for agent in agents:
            agent["depends_on"] = [
                d for d in agent.get("depends_on", []) if 0 <= d < agent_count
            ]

        return {
            "mode": mode,
            "max_rounds": max_rounds,
            "reasoning": reasoning,
            "agents": agents,
            "llm_complexity": llm_complexity,
            "auto": True,
        }

    def _fallback_decompose(self, goal: str) -> dict[str, Any]:
        """Keyword-based fallback when LLM is unavailable."""
        rec = self.recommend_mode(goal)
        mode = rec["mode"]
        complexity = self.estimate_complexity(goal)
        reasoning = f"Автоподбор по ключевым словам: {rec['reason']}"

        text = goal.lower()

        # Gate: simple tasks get a single agent, no reviewer
        if complexity["score"] <= 3:
            has_code = any(
                k in text
                for k in (
                    "код",
                    "code",
                    "напиши",
                    "реализуй",
                    "implement",
                    "build",
                    "создай",
                    "сделай",
                    "fix",
                    "bug",
                    "refactor",
                    ".py",
                    ".js",
                    ".ts",
                    "frontend",
                    "backend",
                    "api",
                    "компонент",
                )
            )
            role = "builder" if has_code else "analyst"
            return {
                "mode": "task_chain",
                "max_rounds": 1,
                "reasoning": "Простая задача — один агент без декомпозиции",
                "agents": [
                    {
                        "id": "auto_1",
                        "name": "Исполнитель",
                        "backend": "provider_api",
                        "role": role,
                        "provider": "",
                        "model": "",
                        "system_prompt": "",
                        "depends_on": [],
                        "priority": 3,
                        "tier": self._infer_tier_from_role(role),
                    }
                ],
                "complexity": complexity,
                "auto": True,
            }

        # Detect task aspects
        has_code = any(
            k in text
            for k in (
                "код",
                "code",
                "напиши",
                "реализуй",
                "implement",
                "build",
                "создай",
                "сделай",
                "fix",
                "bug",
                "refactor",
                ".py",
                ".js",
                ".ts",
                "frontend",
                "backend",
                "api",
                "компонент",
            )
        )
        has_analysis = any(
            k in text
            for k in (
                "анализ",
                "исследуй",
                "research",
                "analyze",
                "review",
                "проверь",
                "аудит",
                "audit",
                "найди",
                "search",
            )
        )
        has_design = any(
            k in text
            for k in (
                "спроектируй",
                "архитектур",
                "design",
                "plan",
                "структур",
            )
        )
        has_testing = any(
            k in text
            for k in (
                "тест",
                "test",
                "coverage",
                "e2e",
                "проверь работу",
            )
        )
        has_docs = any(
            k in text
            for k in (
                "документ",
                "readme",
                "doc",
                "описание",
                "комментари",
            )
        )

        if mode == "agentic_loop":
            agents = [
                {
                    "id": "auto_1",
                    "name": "Планировщик",
                    "backend": "provider_api",
                    "role": "planner",
                    "provider": "",
                    "model": "",
                    "system_prompt": "Создай детальный план выполнения задачи.",
                    "depends_on": [],
                    "priority": 5,
                    "tier": 1,
                },
                {
                    "id": "auto_2",
                    "name": "Исполнитель",
                    "backend": "provider_api",
                    "role": "builder",
                    "provider": "",
                    "model": "",
                    "system_prompt": "Выполни план и предоставь конкретный результат.",
                    "depends_on": [0],
                    "priority": 4,
                    "tier": 1,
                },
                {
                    "id": "auto_3",
                    "name": "Критик",
                    "backend": "provider_api",
                    "role": "critic",
                    "provider": "",
                    "model": "",
                    "system_prompt": "Проверь результат на качество, ошибки и полноту.",
                    "depends_on": [1],
                    "priority": 4,
                    "tier": 2,
                },
            ]
            return {
                "mode": mode,
                "max_rounds": 3,
                "reasoning": reasoning,
                "agents": agents,
                "complexity": complexity,
                "auto": True,
            }

        agents = []
        dep_idx = -1

        if has_analysis:
            agents.append(
                {
                    "id": f"auto_{len(agents) + 1}",
                    "name": "Аналитик",
                    "backend": "provider_api",
                    "role": "analyst",
                    "provider": "",
                    "model": "",
                    "system_prompt": "Проведи глубокий анализ задачи, выяви риски и ограничения.",
                    "depends_on": [],
                    "priority": 5,
                    "tier": 2,
                }
            )
            dep_idx = len(agents) - 1

        if has_design:
            agents.append(
                {
                    "id": f"auto_{len(agents) + 1}",
                    "name": "Архитектор",
                    "backend": "provider_api",
                    "role": "architect",
                    "provider": "",
                    "model": "",
                    "system_prompt": "Спроектируй решение, определи структуру и интерфейсы.",
                    "depends_on": [dep_idx] if dep_idx >= 0 else [],
                    "priority": 4,
                    "tier": 1,
                }
            )
            dep_idx = len(agents) - 1

        if has_code:
            agents.append(
                {
                    "id": f"auto_{len(agents) + 1}",
                    "name": "Разработчик",
                    "backend": "claude_code_cli",
                    "role": "builder",
                    "provider": "",
                    "model": "",
                    "system_prompt": "Реализуй конкретный код и изменения в файлах.",
                    "depends_on": [dep_idx] if dep_idx >= 0 else [],
                    "priority": 4,
                    "tier": 1,
                }
            )
            dep_idx = len(agents) - 1

        if has_testing:
            agents.append(
                {
                    "id": f"auto_{len(agents) + 1}",
                    "name": "Тестировщик",
                    "backend": "claude_code_cli" if has_code else "provider_api",
                    "role": "validator",
                    "provider": "",
                    "model": "",
                    "system_prompt": "Проверь корректность результата, запусти тесты.",
                    "depends_on": [dep_idx] if dep_idx >= 0 else [],
                    "priority": 3,
                    "tier": 2,
                }
            )
            dep_idx = len(agents) - 1

        if has_docs:
            agents.append(
                {
                    "id": f"auto_{len(agents) + 1}",
                    "name": "Документатор",
                    "backend": "provider_api",
                    "role": "summarizer",
                    "provider": "",
                    "model": "",
                    "system_prompt": "Составь документацию и описание результатов.",
                    "depends_on": [dep_idx] if dep_idx >= 0 else [],
                    "priority": 2,
                    "tier": 3,
                }
            )
            dep_idx = len(agents) - 1

        # Only add reviewer for complex tasks (score >= 5)
        if complexity["score"] >= 5:
            agents.append(
                {
                    "id": f"auto_{len(agents) + 1}",
                    "name": "Ревьюер",
                    "backend": "provider_api",
                    "role": "reviewer",
                    "provider": "",
                    "model": "",
                    "system_prompt": "Проверь результат на ошибки, качество и полноту.",
                    "depends_on": [dep_idx] if dep_idx >= 0 else [],
                    "priority": 3,
                    "tier": 2,
                }
            )

        if len(agents) < 2:
            agents.insert(
                0,
                {
                    "id": "auto_0",
                    "name": "Исследователь",
                    "backend": "provider_api",
                    "role": "researcher",
                    "provider": "",
                    "model": "",
                    "system_prompt": "Изучи задачу и собери необходимую информацию.",
                    "depends_on": [],
                    "priority": 5,
                    "tier": 3,
                },
            )
            # Fix all depends_on references (shifted by 1)
            for a in agents[1:]:
                a["depends_on"] = [d + 1 for d in a.get("depends_on", [])]

        return {
            "mode": mode,
            "max_rounds": 3,
            "reasoning": reasoning,
            "agents": agents,
            "complexity": complexity,
            "auto": True,
        }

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
        ]

    def _normalize_agents(self, agents: list[dict[str, Any]]) -> list[AgentSpec]:
        normalized: list[AgentSpec] = []
        n = len(agents or [])
        for idx, raw in enumerate(agents or []):
            backend = str(raw.get("backend", "provider_api")).strip() or "provider_api"
            role = str(raw.get("role", "analyst")).strip() or "analyst"
            name = str(raw.get("name", "")).strip() or f"Agent {idx + 1}"
            # Parse depends_on
            deps = raw.get("depends_on", [])
            if not isinstance(deps, list):
                deps = []
            deps = [
                int(d)
                for d in deps
                if isinstance(d, (int, float)) and 0 <= int(d) < n and int(d) != idx
            ]
            # Parse priority
            try:
                priority = max(1, min(5, int(raw.get("priority", 3))))
            except (ValueError, TypeError):
                priority = 3
            # Parse timeout
            timeout_raw = raw.get("timeout")
            try:
                if timeout_raw is None or (
                    isinstance(timeout_raw, str) and not timeout_raw.strip()
                ):
                    timeout = self._default_timeout_for_backend(backend)
                else:
                    timeout = max(0, int(timeout_raw))
            except (ValueError, TypeError):
                timeout = self._default_timeout_for_backend(backend)
            if timeout > 0:
                timeout_cap = self._max_timeout_for_backend(backend)
                if timeout > timeout_cap:
                    logger.warning(
                        "Agent '%s' timeout %ss exceeds safe limit for %s; capping to %ss.",
                        name,
                        timeout,
                        backend,
                        timeout_cap,
                    )
                    timeout = timeout_cap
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

    async def run_stream(
        self,
        *,
        mode: str,
        goal: str,
        agents: list[dict[str, Any]],
        max_rounds: int = 3,
        apply_changes: bool = False,
        cli_settings: dict[str, Any] | None = None,
        run_id: str | None = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        run_id = str(run_id or uuid.uuid4())
        started_at = datetime.now(timezone.utc).isoformat()
        agent_specs = self._normalize_agents(agents)
        cli_cfg = dict(cli_settings or {})
        if not goal.strip():
            yield {"type": "error", "run_id": run_id, "message": "Goal is required"}
            return
        if not agent_specs:
            yield {
                "type": "error",
                "run_id": run_id,
                "message": "At least one agent is required",
            }
            return

        mode = (mode or "task_chain").strip()
        if mode not in {"task_chain", "pipeline", "orchestration", "agentic_loop"}:
            yield {
                "type": "error",
                "run_id": run_id,
                "message": f"Unsupported mode: {mode}",
            }
            return

        agent_specs, preflight_warnings = await self._preflight_sanitize_agents(
            agent_specs, cli_cfg
        )
        (
            agent_specs,
            smoke_warnings,
            smoke_failures,
        ) = await self._preflight_smoke_heavy_agents(mode, agent_specs, cli_cfg)
        preflight_warnings.extend(smoke_warnings)
        if smoke_failures:
            summary = self._build_failure_report(goal, smoke_failures)
            for warning in preflight_warnings:
                yield {"type": "info", "run_id": run_id, "message": warning}
            yield {"type": "error", "run_id": run_id, "message": summary}
            return

        # Setup cancel event
        cancel_event = asyncio.Event()
        self._cancel_events[run_id] = cancel_event
        self._active_runs[run_id] = {"mode": mode, "started_at": started_at}

        # Compute DAG info for frontend visualization
        dag_info = self._compute_dag_info(agent_specs)

        yield {
            "type": "run_started",
            "run_id": run_id,
            "mode": mode,
            "goal": goal,
            "agents": len(agent_specs),
            "max_rounds": max_rounds,
            "apply_changes": bool(apply_changes),
            "started_at": started_at,
            "dag": dag_info,
            "preflight_warnings": preflight_warnings,
        }

        for warning in preflight_warnings:
            yield {
                "type": "info",
                "run_id": run_id,
                "message": warning,
            }

        final_text = ""
        steps_count = 0
        total_tokens = {"input": 0, "output": 0}
        all_failures: list[dict[str, str]] = []
        stream: AsyncGenerator[dict[str, Any], None]
        if mode == "task_chain":
            stream = self._run_task_chain_stream(goal, agent_specs, cli_cfg, run_id)
        elif mode == "pipeline":
            stream = self._run_pipeline_stream(goal, agent_specs, cli_cfg, run_id)
        elif mode == "orchestration":
            stream = self._run_orchestration_stream(
                goal,
                agent_specs,
                cli_cfg,
                apply_changes=bool(apply_changes),
                run_id=run_id,
            )
        else:
            # Cap max_rounds: settings limit + complexity-based reduction
            settings_max = self._decompose_settings.get("max_rounds", 3)
            max_rounds = min(max_rounds, settings_max)
            if max_rounds > 1:
                _loop_complexity = self.estimate_complexity(goal)
                if _loop_complexity["score"] <= 3:
                    max_rounds = min(max_rounds, 1)
                elif _loop_complexity["score"] <= 5:
                    max_rounds = min(max_rounds, 2)
                elif _loop_complexity["score"] <= 7:
                    max_rounds = min(max_rounds, 3)
            stream = self._run_agentic_loop_stream(
                goal,
                agent_specs,
                max_rounds=max_rounds,
                cli_settings=cli_cfg,
                run_id=run_id,
            )

        try:
            async for event in stream:
                etype = event.get("type")
                payload = dict(event)
                payload["run_id"] = run_id
                payload["emitted_at"] = datetime.now(timezone.utc).isoformat()
                if etype == "step_done":
                    steps_count += 1
                    # Accumulate tokens
                    total_tokens["input"] += int(payload.get("input_tokens", 0) or 0)
                    total_tokens["output"] += int(payload.get("output_tokens", 0) or 0)
                elif etype == "mode_done":
                    final_text = str(payload.get("final_output", "") or "")
                    steps_count = int(
                        payload.get("steps_count", steps_count) or steps_count
                    )
                    all_failures.extend(payload.get("failures") or [])
                    continue
                elif etype == "cancelled":
                    yield payload
                    return
                yield payload
        except asyncio.CancelledError:
            yield {
                "type": "cancelled",
                "run_id": run_id,
                "message": "Оркестрация отменена",
            }
            return
        except Exception as e:
            logger.error("MultiOrchestrator run failed: %s", e, exc_info=True)
            yield {"type": "error", "run_id": run_id, "message": str(e)}
            return
        finally:
            self._cancel_events.pop(run_id, None)
            self._active_runs.pop(run_id, None)

        if all_failures:
            for failure in all_failures:
                await self._save_error(run_id, failure)
            await self._analyze_errors(run_id, all_failures)

        yield {
            "type": "run_done",
            "run_id": run_id,
            "mode": mode,
            "final_output": final_text,
            "steps_count": steps_count,
            "total_input_tokens": total_tokens["input"],
            "total_output_tokens": total_tokens["output"],
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }

    async def _run_task_chain_stream(
        self,
        goal: str,
        agents: list[AgentSpec],
        cli_settings: dict[str, Any],
        run_id: str = "",
    ) -> AsyncGenerator[dict[str, Any], None]:
        prev = ""
        total = len(agents)
        steps_count = 0
        failures: list[dict[str, str]] = []
        successful_outputs = 0

        # Use topological sort to respect dependencies even in chain mode
        layers = self._topological_sort(agents)

        for layer in layers:
            for agent_idx in layer:
                if self._check_cancelled(run_id):
                    yield {
                        "type": "cancelled",
                        "run_id": run_id,
                        "message": "Оркестрация отменена пользователем",
                    }
                    return

                agent = agents[agent_idx]
                idx = agent_idx + 1
                prompt = (
                    goal
                    if not prev
                    else (
                        f"Original goal:\n{goal}\n\nPrevious agent output:\n{prev}\n\n"
                        "Continue and improve the result."
                    )
                )
                yield self._make_step_started(idx, total, agent)
                t0 = time.monotonic()
                output, meta = await self._execute_agent_with_timeout(
                    agent, prompt, cli_settings
                )
                elapsed_s = round(time.monotonic() - t0, 2)
                if self._is_error_meta(meta):
                    failures.append(self._build_failure_entry(agent, meta, output))
                else:
                    prev = output.strip() or prev
                    successful_outputs += 1
                steps_count += 1
                step = self._make_step(idx, total, agent, output, meta)
                step["type"] = "step_done"
                step["progress_pct"] = int((steps_count / max(total, 1)) * 100)
                step["elapsed_s"] = elapsed_s
                yield step

        final_output = (
            prev
            if successful_outputs > 0
            else self._build_failure_report(goal, failures)
        )
        yield {
            "type": "mode_done",
            "final_output": final_output,
            "steps_count": steps_count,
            "failures": failures,
        }

    async def _run_pipeline_stream(
        self,
        goal: str,
        agents: list[AgentSpec],
        cli_settings: dict[str, Any],
        run_id: str = "",
    ) -> AsyncGenerator[dict[str, Any], None]:
        total = len(agents)
        steps_count = 0
        # Cumulative output per agent index for dependency resolution
        outputs: dict[int, str] = {}
        failures: list[dict[str, str]] = []
        successful_outputs = 0

        # Use DAG layers for dependency-aware pipeline execution
        layers = self._topological_sort(agents)

        for layer in layers:
            for agent_idx in layer:
                if self._check_cancelled(run_id):
                    yield {
                        "type": "cancelled",
                        "run_id": run_id,
                        "message": "Оркестрация отменена пользователем",
                    }
                    return

                agent = agents[agent_idx]
                idx = agent_idx + 1
                # Build cumulative input from dependencies (or all previous for pipeline)
                if agent.depends_on:
                    dep_outputs = [outputs[d] for d in agent.depends_on if d in outputs]
                    stage_input = (
                        "\n\n---\n\n".join(dep_outputs) if dep_outputs else goal
                    )
                else:
                    # Default pipeline: all previous outputs cumulative
                    all_prev = [
                        outputs[k] for k in sorted(outputs.keys()) if k < agent_idx
                    ]
                    stage_input = "\n\n---\n\n".join(all_prev) if all_prev else goal

                prompt = (
                    f"Pipeline stage {idx}/{total}\n"
                    f"Goal:\n{goal}\n\n"
                    f"Input from previous stages:\n{stage_input}\n\n"
                    "Produce a high-quality output for the next stage."
                )
                yield self._make_step_started(idx, total, agent)
                t0 = time.monotonic()
                output, meta = await self._execute_agent_with_timeout(
                    agent, prompt, cli_settings
                )
                elapsed_s = round(time.monotonic() - t0, 2)
                if self._is_error_meta(meta):
                    failures.append(self._build_failure_entry(agent, meta, output))
                    # Keep pipeline input stable even on failed stage.
                    outputs[agent_idx] = stage_input
                else:
                    outputs[agent_idx] = output.strip() or stage_input
                    successful_outputs += 1
                steps_count += 1
                step = self._make_step(idx, total, agent, output, meta)
                step["type"] = "step_done"
                step["progress_pct"] = int((steps_count / max(total, 1)) * 100)
                step["elapsed_s"] = elapsed_s
                yield step

        if successful_outputs <= 0:
            final = self._build_failure_report(goal, failures)
        else:
            # Final output is from the last layer's last agent
            last_idx = layers[-1][-1] if layers and layers[-1] else 0
            final = outputs.get(last_idx, goal)
        yield {
            "type": "mode_done",
            "final_output": final,
            "steps_count": steps_count,
            "failures": failures,
        }

    def _build_orchestration_prompt(
        self,
        *,
        goal: str,
        agent: AgentSpec,
        dependency_context: str,
        apply_changes: bool,
    ) -> str:
        if agent.backend in self._HEAVY_BACKENDS:
            stage_hint = (
                "Stage 1/2 (planning only). Focus on decomposition and verification strategy. "
                "Do not run long commands, do not edit files, and keep output concise."
            )
            if apply_changes:
                stage_hint = (
                    "Stage 1/2 (analysis before dedicated execution stage). "
                    "Return only actionable plan items: files, commands, and test checklist."
                )
            return (
                f"Goal:\n{goal}\n\n"
                f"{dependency_context}"
                f"{stage_hint}\n\n"
                "Return:\n"
                "1) top-priority actions\n"
                "2) likely files/areas\n"
                "3) verification commands\n"
                "4) key risks."
            )

        return (
            f"Goal:\n{goal}\n\n"
            f"{dependency_context}"
            "Analyze this goal from your role perspective and return an execution-ready contribution: "
            "concrete fixes, exact files, commands, and verification steps."
        )

    async def _run_orchestration_stream(
        self,
        goal: str,
        agents: list[AgentSpec],
        cli_settings: dict[str, Any],
        *,
        apply_changes: bool = False,
        run_id: str = "",
    ) -> AsyncGenerator[dict[str, Any], None]:
        executor = self._pick_execution_agent(agents) if apply_changes else None
        analysis_agents = [a for a in agents if not executor or a.id != executor.id]
        # Build index map: original index -> analysis_agent
        agent_index_map: dict[int, AgentSpec] = {}
        for orig_idx, a in enumerate(agents):
            if not executor or a.id != executor.id:
                agent_index_map[orig_idx] = a

        total = len(analysis_agents) + (1 if executor else 0)
        if total <= 0:
            total = len(agents)

        # DAG-aware parallel execution: process layers in topological order
        # Each layer runs in parallel, respecting dependencies from previous layers
        analysis_specs = [agents[i] for i in sorted(agent_index_map.keys())]
        layers = self._topological_sort(analysis_specs)

        ordered_outputs: dict[int, str] = {}
        ordered_meta: dict[int, dict[str, Any]] = {}
        steps_count = 0
        step_times: list[float] = []
        failures: list[dict[str, str]] = []

        for layer_idx, layer in enumerate(layers):
            if self._check_cancelled(run_id):
                yield {
                    "type": "cancelled",
                    "run_id": run_id,
                    "message": "Оркестрация отменена пользователем",
                }
                return

            yield {
                "type": "layer_started",
                "layer": layer_idx + 1,
                "total_layers": len(layers),
                "agents_in_layer": len(layer),
            }

            # Start all agents in this layer in parallel
            pending: dict[asyncio.Task, tuple[int, AgentSpec]] = {}
            for agent_idx in layer:
                if agent_idx >= len(analysis_specs):
                    continue
                agent = analysis_specs[agent_idx]
                idx = agent_idx + 1

                # Build prompt with dependency context if available
                dep_context = ""
                if agent.depends_on:
                    dep_parts = []
                    for dep in agent.depends_on:
                        if dep in ordered_outputs:
                            dep_parts.append(
                                f"[Agent #{dep + 1} output]:\n{ordered_outputs[dep]}"
                            )
                    if dep_parts:
                        dep_context = (
                            "\n\nContext from dependent agents:\n"
                            + "\n\n".join(dep_parts)
                            + "\n\n"
                        )

                prompt = self._build_orchestration_prompt(
                    goal=goal,
                    agent=agent,
                    dependency_context=dep_context,
                    apply_changes=bool(executor),
                )
                yield self._make_step_started(idx, total, agent)
                task = asyncio.create_task(
                    self._execute_agent_with_timeout(agent, prompt, cli_settings)
                )
                pending[task] = (agent_idx, agent)

            while pending:
                if self._check_cancelled(run_id):
                    for t in pending:
                        t.cancel()
                    yield {
                        "type": "cancelled",
                        "run_id": run_id,
                        "message": "Оркестрация отменена пользователем",
                    }
                    return

                done_set, _ = await asyncio.wait(
                    set(pending.keys()),
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for done in done_set:
                    agent_idx, agent = pending.pop(done)
                    idx = agent_idx + 1
                    try:
                        output, meta = await done
                    except Exception as e:
                        message = str(e).strip() or "unknown failure"
                        output = f"[ERROR: {message}]"
                        meta = {
                            "provider": "error",
                            "model": "",
                            "tools": [],
                            "error_kind": self._classify_error_message(message),
                            "error_message": message,
                            "input_tokens": 0,
                            "output_tokens": 0,
                        }
                    elapsed_s = round(meta.get("elapsed_s", 0), 2)
                    step_times.append(elapsed_s)
                    ordered_outputs[agent_idx] = output
                    ordered_meta[agent_idx] = meta
                    if self._is_error_meta(meta):
                        failures.append(self._build_failure_entry(agent, meta, output))
                    steps_count += 1
                    step = self._make_step(idx, total, agent, output, meta)
                    step["type"] = "step_done"
                    step["progress_pct"] = int((steps_count / max(total, 1)) * 100)
                    step["elapsed_s"] = elapsed_s
                    step["layer"] = layer_idx + 1
                    # ETA estimation
                    if step_times and steps_count < total:
                        avg_time = sum(step_times) / len(step_times)
                        remaining = total - steps_count
                        step["eta_s"] = round(avg_time * remaining, 1)
                    yield step

            yield {
                "type": "layer_done",
                "layer": layer_idx + 1,
                "total_layers": len(layers),
            }

        assembled = []
        for idx in sorted(ordered_outputs):
            if self._is_error_meta(ordered_meta.get(idx)):
                continue
            assembled.append(f"Agent {idx + 1}:\n{ordered_outputs[idx]}")
        merged_input = "\n\n".join(assembled)

        if self._check_cancelled(run_id):
            yield {
                "type": "cancelled",
                "run_id": run_id,
                "message": "Оркестрация отменена перед синтезом",
            }
            return

        if not merged_input.strip():
            summary = self._build_failure_report(goal, failures)
            yield {
                "type": "synthesis_skipped",
                "reason": "all_agents_failed",
                "failed_agents": len(failures),
            }
            yield {
                "type": "mode_done",
                "final_output": summary,
                "steps_count": steps_count,
                "failures": failures,
            }
            return

        if failures:
            failure_lines = [
                f"- {f.get('agent', 'Agent')}: {f.get('kind', 'runtime')} — {f.get('message', '')}"
                for f in failures[:8]
            ]
            merged_input = (
                f"{merged_input}\n\n"
                "---\n"
                "NOTE (not part of the answer — for context only): "
                "the following agents did not produce output:\n"
                + "\n".join(failure_lines)
            )

        yield {"type": "synthesis_started", "steps_count": steps_count}
        summary = await self._synthesize(goal, merged_input)
        yield {"type": "synthesis_done", "preview": summary[:280]}

        final_output = summary
        if executor:
            exec_index = steps_count + 1
            yield {
                "type": "execution_started",
                "index": exec_index,
                "total": total,
                "agent_id": executor.id,
                "agent_name": executor.name,
                "backend": executor.backend,
                "role": executor.role,
            }
            yield self._make_step_started(exec_index, total, executor)
            execution_prompt = (
                f"Goal:\n{goal}\n\n"
                f"Synthesized implementation plan:\n{summary}\n\n"
                "You are the execution agent in a real workspace. Apply the required changes directly to files, "
                "run relevant verification commands/tests, and then report exactly:\n"
                "1) files changed\n2) commands run\n3) results\n4) remaining issues."
            )
            t0 = time.monotonic()
            exec_output, exec_meta = await self._execute_agent_with_timeout(
                executor, execution_prompt, cli_settings
            )
            elapsed_s = round(time.monotonic() - t0, 2)
            steps_count += 1
            exec_step = self._make_step(
                exec_index, total, executor, exec_output, exec_meta
            )
            exec_step["type"] = "step_done"
            exec_step["progress_pct"] = int((steps_count / max(total, 1)) * 100)
            exec_step["elapsed_s"] = elapsed_s
            yield exec_step
            yield {
                "type": "execution_done",
                "index": exec_index,
                "total": total,
                "agent_id": executor.id,
                "agent_name": executor.name,
                "preview": (exec_output or "").strip()[:280],
            }
            final_output = (
                f"Implementation Plan:\n{summary}\n\nExecution Report:\n{exec_output}"
            ).strip()

        yield {
            "type": "mode_done",
            "final_output": final_output,
            "steps_count": steps_count,
            "failures": failures,
        }

    async def _run_agentic_loop_stream(
        self,
        goal: str,
        agents: list[AgentSpec],
        *,
        max_rounds: int,
        cli_settings: dict[str, Any],
        run_id: str = "",
    ) -> AsyncGenerator[dict[str, Any], None]:
        planner = agents[0]
        worker = agents[1] if len(agents) > 1 else agents[0]
        critic = agents[2] if len(agents) > 2 else agents[-1]

        context = f"Goal:\n{goal}"
        step_idx = 0
        total_steps = max(1, max_rounds) * 3
        round_times: list[float] = []
        failures: list[dict[str, str]] = []
        successful_steps = 0

        for round_num in range(1, max(1, max_rounds) + 1):
            if self._check_cancelled(run_id):
                yield {
                    "type": "cancelled",
                    "run_id": run_id,
                    "message": "Оркестрация отменена пользователем",
                }
                return

            round_t0 = time.monotonic()
            yield {
                "type": "round_started",
                "round": round_num,
                "max_rounds": max_rounds,
                "progress_pct": int(((round_num - 1) / max(max_rounds, 1)) * 100),
            }

            # ── Planner ──
            plan_prompt = (
                f"{context}\n\nRound {round_num}: create a concise next-step plan."
            )
            step_idx += 1
            yield self._make_step_started(
                step_idx, total_steps, planner, round_num=round_num
            )
            t0 = time.monotonic()
            plan_out, plan_meta = await self._execute_agent_with_timeout(
                planner, plan_prompt, cli_settings
            )
            elapsed_s = round(time.monotonic() - t0, 2)
            plan_step = self._make_step(
                step_idx, total_steps, planner, plan_out, plan_meta, round_num
            )
            plan_step["type"] = "step_done"
            plan_step["progress_pct"] = int((step_idx / max(total_steps, 1)) * 100)
            plan_step["elapsed_s"] = elapsed_s
            yield plan_step
            if self._is_error_meta(plan_meta):
                failures.append(self._build_failure_entry(planner, plan_meta, plan_out))
            else:
                successful_steps += 1

            if self._check_cancelled(run_id):
                yield {
                    "type": "cancelled",
                    "run_id": run_id,
                    "message": "Оркестрация отменена пользователем",
                }
                return

            # ── Worker ──
            work_prompt = f"{context}\n\nPlan:\n{plan_out}\n\nExecute the plan and provide concrete output."
            step_idx += 1
            yield self._make_step_started(
                step_idx, total_steps, worker, round_num=round_num
            )
            t0 = time.monotonic()
            work_out, work_meta = await self._execute_agent_with_timeout(
                worker, work_prompt, cli_settings
            )
            elapsed_s = round(time.monotonic() - t0, 2)
            work_step = self._make_step(
                step_idx, total_steps, worker, work_out, work_meta, round_num
            )
            work_step["type"] = "step_done"
            work_step["progress_pct"] = int((step_idx / max(total_steps, 1)) * 100)
            work_step["elapsed_s"] = elapsed_s
            yield work_step
            if self._is_error_meta(work_meta):
                failures.append(self._build_failure_entry(worker, work_meta, work_out))
            else:
                successful_steps += 1

            if self._check_cancelled(run_id):
                yield {
                    "type": "cancelled",
                    "run_id": run_id,
                    "message": "Оркестрация отменена пользователем",
                }
                return

            # ── Critic ──
            review_prompt = (
                f"Goal:\n{goal}\n\nLatest output:\n{work_out}\n\n"
                "Critique the result and say if done. Start with `COMPLETE` if done, "
                "or `CONTINUE` if more iterations are needed."
            )
            step_idx += 1
            yield self._make_step_started(
                step_idx, total_steps, critic, round_num=round_num
            )
            t0 = time.monotonic()
            review_out, review_meta = await self._execute_agent_with_timeout(
                critic, review_prompt, cli_settings
            )
            elapsed_s = round(time.monotonic() - t0, 2)
            review_step = self._make_step(
                step_idx, total_steps, critic, review_out, review_meta, round_num
            )
            review_step["type"] = "step_done"
            review_step["progress_pct"] = int((step_idx / max(total_steps, 1)) * 100)
            review_step["elapsed_s"] = elapsed_s
            yield review_step
            if self._is_error_meta(review_meta):
                failures.append(
                    self._build_failure_entry(critic, review_meta, review_out)
                )
            else:
                successful_steps += 1

            context = (
                f"Goal:\n{goal}\n\n"
                f"Plan:\n{plan_out}\n\n"
                f"Execution:\n{work_out}\n\n"
                f"Review:\n{review_out}"
            )

            round_elapsed = round(time.monotonic() - round_t0, 2)
            round_times.append(round_elapsed)
            complete = review_out.upper().lstrip().startswith("COMPLETE")

            # ETA for remaining rounds
            eta_s = None
            if not complete and round_num < max_rounds and round_times:
                avg_round = sum(round_times) / len(round_times)
                eta_s = round(avg_round * (max_rounds - round_num), 1)

            yield {
                "type": "round_done",
                "round": round_num,
                "complete": complete,
                "progress_pct": int((step_idx / max(total_steps, 1)) * 100),
                "round_elapsed_s": round_elapsed,
                "eta_s": eta_s,
            }
            if successful_steps <= 0 and round_num == 1:
                yield {
                    "type": "synthesis_skipped",
                    "reason": "all_agents_failed",
                    "failed_agents": len(failures),
                }
                yield {
                    "type": "mode_done",
                    "final_output": self._build_failure_report(goal, failures),
                    "steps_count": step_idx,
                    "failures": failures,
                }
                return
            if complete:
                break

        if successful_steps <= 0:
            summary = self._build_failure_report(goal, failures)
            yield {
                "type": "synthesis_skipped",
                "reason": "all_agents_failed",
                "failed_agents": len(failures),
            }
        else:
            yield {"type": "synthesis_started", "steps_count": step_idx}
            summary = await self._synthesize(goal, context)
            yield {"type": "synthesis_done", "preview": summary[:280]}
        yield {
            "type": "mode_done",
            "final_output": summary,
            "steps_count": step_idx,
            "failures": failures,
        }

    def _make_step(
        self,
        index: int,
        total: int,
        agent: AgentSpec,
        output: str,
        meta: dict[str, Any],
        round_num: int | None = None,
    ) -> dict[str, Any]:
        # Actual model used (from execution result)
        actual_model = meta.get("model", "")
        actual_provider = meta.get("provider", "")

        step = {
            "index": index,
            "total": total,
            "agent_id": agent.id,
            "agent_name": agent.name,
            "backend": agent.backend,
            "role": agent.role,
            "provider": actual_provider,
            "model": actual_model,
            "requested_model": agent.model or "",
            "requested_provider": agent.provider or "",
            "tools": meta.get("tools", []),
            "output": output,
            "preview": (output or "").strip()[:280],
            # Token tracking
            "input_tokens": meta.get("input_tokens", 0),
            "output_tokens": meta.get("output_tokens", 0),
            "error_kind": meta.get("error_kind", ""),
            "error_message": meta.get("error_message", ""),
        }
        if round_num is not None:
            step["round"] = round_num
        # Log model mismatch for debugging
        if agent.model and actual_model and agent.model != actual_model:
            logger.warning(
                "Model mismatch for agent '%s': requested=%s, actual=%s",
                agent.name,
                agent.model,
                actual_model,
            )
        return step

    async def _execute_agent_with_timeout(
        self,
        agent: AgentSpec,
        prompt: str,
        cli_settings: dict[str, Any],
        retries: int = 1,
    ) -> tuple[str, dict[str, Any]]:
        """Execute an agent with optional timeout and retry on failure."""
        timeout = agent.timeout if agent.timeout > 0 else None
        max_attempts = max(1, retries)
        attempt = 0
        fallback_retry_pending = bool(agent.model)
        active_agent = agent
        active_prompt = prompt
        last_error_message = ""
        last_error_kind = "runtime"
        used_model_fallback = False
        used_prompt_compaction_fallback = False
        prompt_compaction_retry_pending = agent.backend in self._HEAVY_BACKENDS
        codex_emergency_retry_pending = agent.backend == "codex_cli"

        while True:
            attempt += 1
            try:
                t0 = time.monotonic()
                if timeout:
                    output, meta = await asyncio.wait_for(
                        self._execute_agent(active_agent, active_prompt, cli_settings),
                        timeout=timeout,
                    )
                else:
                    output, meta = await self._execute_agent(
                        active_agent, active_prompt, cli_settings
                    )
                meta["elapsed_s"] = round(time.monotonic() - t0, 2)
                meta["attempt"] = attempt
                if used_model_fallback:
                    meta["used_fallback_model"] = True
                if used_prompt_compaction_fallback:
                    meta["used_prompt_compaction_fallback"] = True
                return output, meta
            except asyncio.TimeoutError:
                last_error_message = (
                    f"Agent '{active_agent.name}' timed out after {timeout}s"
                )
                last_error_kind = "timeout"
                logger.warning(
                    "Agent '%s' timed out after %ds (attempt %d/%d)",
                    active_agent.name,
                    timeout,
                    attempt,
                    max_attempts,
                )
            except Exception as e:
                last_error_message = str(e).strip() or "unknown failure"
                last_error_kind = self._classify_error_message(last_error_message)
                logger.warning(
                    "Agent '%s' failed (attempt %d/%d): %s",
                    active_agent.name,
                    attempt,
                    max_attempts,
                    e,
                )

                if (
                    last_error_kind == "invalid_model"
                    and fallback_retry_pending
                    and bool(active_agent.model)
                ):
                    logger.warning(
                        "Agent '%s' failed with invalid model '%s'; retrying with backend default model.",
                        active_agent.name,
                        active_agent.model,
                    )
                    active_agent = replace(active_agent, model="")
                    fallback_retry_pending = False
                    used_model_fallback = True
                    continue

                if (
                    last_error_kind == "prompt_overflow"
                    and prompt_compaction_retry_pending
                    and active_agent.backend in self._HEAVY_BACKENDS
                ):
                    compacted_prompt = self._compact_prompt_for_heavy_backend(
                        active_agent.backend,
                        active_prompt,
                        aggressive=True,
                    )
                    prompt_compaction_retry_pending = False
                    if compacted_prompt != active_prompt:
                        logger.warning(
                            "Agent '%s' hit prompt overflow; retrying with aggressive prompt compaction (%d -> %d chars).",
                            active_agent.name,
                            len(active_prompt),
                            len(compacted_prompt),
                        )
                        active_prompt = compacted_prompt
                        used_prompt_compaction_fallback = True
                        continue

                if (
                    last_error_kind == "prompt_overflow"
                    and codex_emergency_retry_pending
                    and active_agent.backend == "codex_cli"
                ):
                    emergency_prompt = self._build_codex_emergency_prompt(active_prompt)
                    emergency_prompt = self._compact_prompt_for_heavy_backend(
                        "codex_cli",
                        emergency_prompt,
                        aggressive=True,
                    )
                    codex_emergency_retry_pending = False
                    if emergency_prompt != active_prompt:
                        logger.warning(
                            "Agent '%s' still hit Codex overflow after aggressive compaction; retrying with emergency prompt (%d -> %d chars).",
                            active_agent.name,
                            len(active_prompt),
                            len(emergency_prompt),
                        )
                        active_prompt = emergency_prompt
                        used_prompt_compaction_fallback = True
                        continue

            if attempt >= max_attempts:
                break

        error_msg = f"[ERROR: {last_error_message or 'unknown failure'}]"
        return error_msg, {
            "provider": "error",
            "model": "",
            "tools": [],
            "elapsed_s": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "error_kind": last_error_kind,
            "error_message": last_error_message or "unknown failure",
            "attempt": attempt,
            "used_fallback_model": used_model_fallback,
            "used_prompt_compaction_fallback": used_prompt_compaction_fallback,
        }

    @staticmethod
    def _pick_execution_agent(agents: list[AgentSpec]) -> AgentSpec | None:
        for agent in agents:
            if agent.backend in {"codex_cli", "claude_code_cli"}:
                return agent
        for agent in agents:
            if agent.role == "builder":
                return agent
        return None

    def _make_step_started(
        self,
        index: int,
        total: int,
        agent: AgentSpec,
        round_num: int | None = None,
    ) -> dict[str, Any]:
        payload = {
            "type": "step_started",
            "index": index,
            "total": total,
            "agent_id": agent.id,
            "agent_name": agent.name,
            "backend": agent.backend,
            "role": agent.role,
            "progress_pct": int(((index - 1) / max(total, 1)) * 100),
        }
        if round_num is not None:
            payload["round"] = round_num
        return payload

    async def _synthesize(self, goal: str, combined: str) -> str:
        if not (combined or "").strip():
            return "Synthesis skipped: no successful agent output."
        route = self.router.select_provider(
            TaskType.REASONING, prefer_light=False, needs_tools=False
        )
        if not route:
            return combined
        provider, model = route
        messages = [
            Message(
                role="system",
                content=(
                    "You are a synthesis orchestrator. Merge agent outputs into one coherent final answer. "
                    "Use only facts present in the input. Do not fabricate completed work. "
                    "If some agents failed (timeout, error), mention it in ONE sentence at the very end. "
                    "Do NOT let failures dominate — lead with successful results.\n"
                    "CRITICAL OUTPUT RULES:\n"
                    "- Never narrate your synthesis process.\n"
                    "- Never produce status-report headers like 'Общий статус:', 'Статус интеграции:', "
                    "'Integration status:', 'Overall result:'.\n"
                    "- Do NOT start with 'We received…', 'Synthesizing…', 'Based on agent results…', "
                    "'Partially successful…'.\n"
                    "- Do NOT classify the result (success/failure/partial) — just give the answer.\n"
                    "- Start directly with the substantive content."
                ),
            ),
            Message(
                role="user",
                content=f"Goal:\n{goal}\n\nAgent outputs:\n{combined}\n\nReturn final merged answer.",
            ),
        ]
        try:
            result = await provider.complete(messages=messages, model=model, tools=None)
            return (result.content or combined).strip()
        except Exception as e:
            logger.warning("Synthesis failed, returning merged input directly: %s", e)
            return combined

    async def _execute_agent(
        self,
        agent: AgentSpec,
        prompt: str,
        cli_settings: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        backend = agent.backend
        original_prompt = prompt
        prompt = self._compact_prompt_for_heavy_backend(backend, prompt)
        if prompt != original_prompt:
            logger.info(
                "Compacted prompt for backend '%s' from %d to %d chars",
                backend,
                len(original_prompt),
                len(prompt),
            )
        role_prompt = self._roles.get(agent.role, "")
        if agent.system_prompt:
            system_prompt = f"{role_prompt}\n\n{agent.system_prompt}".strip()
        else:
            system_prompt = role_prompt.strip()

        if backend == "provider_api":
            return await self._run_provider_agent(agent, prompt, system_prompt)
        if backend == "claude_code_cli":
            return await self._run_claude_agent(
                agent, prompt, system_prompt, cli_settings
            )
        if backend == "codex_cli":
            return await self._run_codex_agent(
                agent, prompt, system_prompt, cli_settings
            )
        if backend == "cursor_cli":
            return await self._run_cursor_agent(
                agent, prompt, system_prompt, cli_settings
            )
        raise RuntimeError(f"Unsupported backend: {backend}")

    async def _run_provider_agent(
        self,
        agent: AgentSpec,
        prompt: str,
        system_prompt: str,
    ) -> tuple[str, dict[str, Any]]:
        task_type = (
            TaskType.CODING if self._is_coding_prompt(prompt) else TaskType.REASONING
        )

        # Use agent tier and prefer_light_models setting for model selection
        # Tier semantics: 1=strong, 2=medium, 3=weak. Higher = weaker model OK.
        # prefer_light_models only governs tier=0 (auto) agents.
        # Agents with explicit tier never use prefer_light (they need their tier's strength).
        agent_tier = getattr(agent, "tier", 0) or 0
        if agent_tier > 0:
            prefer_light = False
            max_tier = agent_tier
        else:
            prefer_light = self._decompose_settings.get("prefer_light_models", True)
            max_tier = 3

        provider = None
        model = ""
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

        messages = []
        if system_prompt:
            messages.append(Message(role="system", content=system_prompt))
        messages.append(Message(role="user", content=prompt))
        result = await provider.complete(messages=messages, model=model, tools=None)
        text = (result.content or "").strip()
        # Extract token counts if available
        input_tokens = getattr(result, "input_tokens", 0) or 0
        output_tokens = getattr(result, "output_tokens", 0) or 0
        return text, {
            "provider": provider.name,
            "model": model,
            "tools": [],
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
        }

    async def _run_claude_agent(
        self,
        agent: AgentSpec,
        prompt: str,
        system_prompt: str,
        cli_settings: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        model = agent.model or str(cli_settings.get("claude_model", "")).strip()
        allowed_tools = cli_settings.get("claude_allowed_tools")
        if not isinstance(allowed_tools, list) or not allowed_tools:
            allowed_tools = ClaudeBridge.DEFAULT_TOOLS

        bridge = ClaudeBridge(
            system_prompt=system_prompt,
            model=model,
            allowed_tools=allowed_tools,
        )
        chunks: list[str] = []
        tools: list[str] = []
        done_model = model  # Start with the requested model
        try:
            async for event in bridge.stream_response(prompt):
                etype = event.get("type")
                if etype == "chunk":
                    chunks.append(str(event.get("data", "")))
                elif etype == "tool":
                    tools.append(str(event.get("name", "")))
                elif etype == "done":
                    # Prefer the model reported by CLI, fall back to what we requested
                    reported_model = str(event.get("model", "")).strip()
                    if reported_model and reported_model != "claude":
                        done_model = reported_model
                    elif not done_model:
                        done_model = reported_model or "claude"
                elif etype == "error":
                    raise RuntimeError(str(event.get("message", "Claude CLI failed")))
        finally:
            await bridge.disconnect()

        text = "".join(chunks).strip()
        return text, {
            "provider": "claude-code",
            "model": done_model or model or "claude",
            "tools": tools,
            "input_tokens": 0,  # Claude CLI doesn't report tokens directly
            "output_tokens": len(text.split()),  # Approximate
        }

    async def _run_codex_agent(
        self,
        agent: AgentSpec,
        prompt: str,
        system_prompt: str,
        cli_settings: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        model = agent.model or str(cli_settings.get("codex_model", "")).strip()
        sandbox = (
            str(cli_settings.get("codex_sandbox", "workspace-write")).strip()
            or "workspace-write"
        )
        approval = str(cli_settings.get("codex_approval", "never")).strip() or "never"
        working_dir = str(cli_settings.get("codex_working_dir", "")).strip()
        if not working_dir:
            try:
                working_dir = os.getcwd()
            except Exception:
                working_dir = ""

        full_prompt = prompt if not system_prompt else f"{system_prompt}\n\n{prompt}"
        original_full_prompt = full_prompt
        full_prompt = self._compact_prompt_for_heavy_backend("codex_cli", full_prompt)
        if full_prompt != original_full_prompt:
            logger.info(
                "Compacted Codex full prompt from %d to %d chars",
                len(original_full_prompt),
                len(full_prompt),
            )
        bridge = CodexBridge(
            model=model,
            sandbox=sandbox,
            approval=approval,
            working_dir=working_dir,
            skip_git_repo_check=True,
        )
        chunks: list[str] = []
        tools: list[str] = []
        done_model = model  # Start with the requested model
        async for event in bridge.stream_response(full_prompt):
            etype = event.get("type")
            if etype == "chunk":
                chunks.append(str(event.get("data", "")))
            elif etype == "tool":
                tools.append(str(event.get("name", "")))
            elif etype == "done":
                reported_model = str(event.get("model", "")).strip()
                if reported_model and reported_model not in (
                    "default",
                    "codex-default",
                ):
                    done_model = reported_model
                elif not done_model:
                    done_model = reported_model or "codex-default"
            elif etype == "error":
                raise RuntimeError(str(event.get("message", "Codex CLI failed")))

        text = "\n".join([c for c in chunks if c.strip()]).strip()
        return text, {
            "provider": "codex-cli",
            "model": done_model or model or "codex-default",
            "tools": tools,
            "input_tokens": 0,  # Codex CLI doesn't report tokens directly
            "output_tokens": len(text.split()),  # Approximate
        }

    async def _run_cursor_agent(
        self,
        agent: AgentSpec,
        prompt: str,
        system_prompt: str,
        cli_settings: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        model = agent.model or str(cli_settings.get("cursor_model", "")).strip()
        cmd = str(cli_settings.get("cursor_cmd", "") or "agent").strip() or "agent"
        print_mode = bool(cli_settings.get("cursor_print_mode", True))
        working_dir = str(cli_settings.get("cursor_working_dir", "")).strip()
        if not working_dir:
            try:
                working_dir = os.getcwd()
            except Exception:
                working_dir = ""

        full_prompt = prompt if not system_prompt else f"{system_prompt}\n\n{prompt}"
        original_full_prompt = full_prompt
        full_prompt = self._compact_prompt_for_heavy_backend("cursor_cli", full_prompt)
        if full_prompt != original_full_prompt:
            logger.info(
                "Compacted Cursor full prompt from %d to %d chars",
                len(original_full_prompt),
                len(full_prompt),
            )

        bridge = CursorBridge(
            model=model,
            cmd=cmd,
            print_mode=print_mode,
            working_dir=working_dir,
        )
        chunks: list[str] = []
        tools: list[str] = []
        done_model = model
        async for event in bridge.stream_response(full_prompt):
            etype = event.get("type")
            if etype == "chunk":
                chunks.append(str(event.get("data", "")))
            elif etype == "tool":
                tools.append(str(event.get("name", "")))
            elif etype == "done":
                reported_model = str(event.get("model", "")).strip()
                if reported_model and reported_model not in (
                    "default",
                    "cursor-default",
                ):
                    done_model = reported_model
                elif not done_model:
                    done_model = reported_model or "cursor-default"
            elif etype == "error":
                raise RuntimeError(str(event.get("message", "Cursor CLI failed")))

        text = "\n".join([c for c in chunks if c.strip()]).strip()
        return text, {
            "provider": "cursor-cli",
            "model": done_model or model or "cursor-default",
            "tools": tools,
            "input_tokens": 0,  # Cursor CLI doesn't report tokens directly
            "output_tokens": len(text.split()),  # Approximate
        }

    @staticmethod
    def _is_coding_prompt(prompt: str) -> bool:
        p = prompt.lower()
        keywords = (
            "code",
            "bug",
            "fix",
            "test",
            "refactor",
            "api",
            "frontend",
            "backend",
            ".py",
            ".js",
        )
        return any(k in p for k in keywords)
