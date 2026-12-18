"""Unified BridgeManager — single entry point for all CLI bridge integrations.

Responsibilities:
- Load bridge configuration from data/bridges.yaml
- Auto-discover available CLI tools in PATH
- Provide unified execute/stream/status interface
- Centralized health monitoring and logging
- Graceful degradation when bridges are unavailable
- Dynamic configuration reload
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncGenerator

import yaml

logger = logging.getLogger(__name__)

# Project root (parent of core/)
_PROJECT_ROOT = Path(__file__).parent.parent


@dataclass
class BridgeHealth:
    """Health status for a single bridge."""

    available: bool = False
    version: str = ""
    last_check: float = 0.0
    last_error: str = ""
    total_calls: int = 0
    total_errors: int = 0
    avg_latency_ms: float = 0.0

    @property
    def healthy(self) -> bool:
        return self.available and not self.last_error

    def record_call(self, latency_ms: float, error: str = "") -> None:
        self.total_calls += 1
        if error:
            self.total_errors += 1
            self.last_error = error
        else:
            self.last_error = ""
        # Running average
        if self.avg_latency_ms == 0:
            self.avg_latency_ms = latency_ms
        else:
            self.avg_latency_ms = self.avg_latency_ms * 0.8 + latency_ms * 0.2


@dataclass
class BridgeInfo:
    """Resolved bridge metadata from config."""

    name: str
    type: str = "cli"
    cli_name: str = ""
    description: str = ""
    enabled: bool = True
    streaming: bool = False
    defaults: dict = field(default_factory=dict)
    env: dict = field(default_factory=dict)
    health_config: dict = field(default_factory=dict)
    allowed_tools: list[str] = field(default_factory=list)
    append_system_prompt: str = ""
    mcp_config: str = ""
    output_schema: str = ""
    raw_config: dict = field(default_factory=dict)


class BridgeManager:
    """Unified manager for all CLI bridge integrations.

    Usage:
        manager = BridgeManager()
        await manager.initialize()

        # Check what's available
        status = await manager.discover()

        # Execute a bridge
        result = await manager.execute("claude", "Explain this code")

        # Stream a bridge
        async for event in manager.stream("codex", "Fix the bug"):
            print(event)
    """

    def __init__(
        self,
        config_path: str | Path = "",
        tool_registry: Any = None,
    ):
        self._config_path = (
            Path(config_path)
            if config_path
            else _PROJECT_ROOT / "data" / "bridges.yaml"
        )
        self._tool_registry = tool_registry
        self._bridges: dict[str, BridgeInfo] = {}
        self._health: dict[str, BridgeHealth] = {}
        self._instances: dict[str, Any] = {}  # Lazy-loaded bridge instances
        self._global_config: dict = {}
        self._initialized = False
        self._lock = asyncio.Lock()

    async def initialize(self) -> None:
        """Load configuration and discover available bridges."""
        async with self._lock:
            if self._initialized:
                return
            self._load_config()
            await self._discover_all()
            self._initialized = True
            logger.info(
                "BridgeManager initialized: %d bridges configured, %d available",
                len(self._bridges),
                sum(1 for h in self._health.values() if h.available),
            )

    def _load_config(self) -> None:
        """Load bridge configuration from YAML."""
        if not self._config_path.exists():
            logger.warning("Bridge config not found: %s", self._config_path)
            return

        try:
            with open(self._config_path, encoding="utf-8") as f:
                raw = yaml.safe_load(f) or {}
        except Exception as e:
            logger.error("Failed to load bridge config: %s", e)
            return

        self._global_config = raw.get("global", {})

        bridges_raw = raw.get("bridges", {})
        for name, cfg in bridges_raw.items():
            if not isinstance(cfg, dict):
                continue
            info = BridgeInfo(
                name=name,
                type=cfg.get("type", "cli"),
                cli_name=cfg.get("cli_name", name),
                description=cfg.get("description", ""),
                enabled=cfg.get("enabled", True),
                streaming=cfg.get("streaming", False),
                defaults=cfg.get("defaults", {}),
                env=cfg.get("env", {}),
                health_config=cfg.get("health", {}),
                allowed_tools=cfg.get("allowed_tools", []),
                append_system_prompt=cfg.get("append_system_prompt", "").strip(),
                mcp_config=cfg.get("mcp_config", ""),
                output_schema=cfg.get("output_schema", ""),
                raw_config=dict(cfg),
            )
            self._bridges[name] = info
            self._health[name] = BridgeHealth()

    async def _discover_all(self) -> None:
        """Check availability of all configured bridges."""
        tasks = []
        for name, info in self._bridges.items():
            if info.enabled:
                tasks.append(self._check_bridge(name, info))
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _check_bridge(self, name: str, info: BridgeInfo) -> None:
        """Check if a single bridge CLI is available."""
        health = self._health[name]
        health.last_check = time.monotonic()

        exe = shutil.which(info.cli_name)
        if not exe:
            health.available = False
            health.last_error = f"{info.cli_name} not found in PATH"
            logger.debug("Bridge %s: CLI not found (%s)", name, info.cli_name)
            return

        health.available = True
        health.last_error = ""

        # Try to get version
        test_args = info.health_config.get("test_args", ["--version"])
        timeout = info.health_config.get("timeout_s", 10)

        try:
            from core.cli_base import resolve_cmd_prefix

            cmd = resolve_cmd_prefix(exe) + list(test_args)
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
            text = (out or b"").decode("utf-8", errors="replace").strip()
            if proc.returncode == 0:
                health.version = text[:200]
                logger.info("Bridge %s: available (v%s)", name, text[:80])
            else:
                health.last_error = text[:200] or f"exit code {proc.returncode}"
                logger.warning(
                    "Bridge %s: check failed — %s", name, health.last_error[:100]
                )
        except asyncio.TimeoutError:
            health.last_error = "health check timed out"
            logger.warning("Bridge %s: health check timed out", name)
        except Exception as e:
            health.last_error = str(e)
            logger.warning("Bridge %s: health check error — %s", name, e)

    # ── Public API ──────────────────────────────────────────────────────

    async def discover(self) -> dict[str, dict]:
        """Return discovery status for all bridges.

        Returns dict like:
        {
            "claude": {"available": True, "version": "1.2.3", "description": "...", ...},
            "codex":  {"available": False, "error": "not found", ...},
        }
        """
        if not self._initialized:
            await self.initialize()

        result = {}
        for name, info in self._bridges.items():
            h = self._health.get(name, BridgeHealth())
            result[name] = {
                "name": name,
                "type": info.type,
                "cli_name": info.cli_name,
                "description": info.description,
                "enabled": info.enabled,
                "streaming": info.streaming,
                "available": h.available,
                "version": h.version,
                "error": h.last_error,
                "total_calls": h.total_calls,
                "total_errors": h.total_errors,
                "avg_latency_ms": round(h.avg_latency_ms, 1),
            }
        return result

    def status(self) -> dict[str, BridgeHealth]:
        """Return health status for all bridges."""
        return dict(self._health)

    def is_available(self, bridge_name: str) -> bool:
        """Check if a specific bridge is available."""
        h = self._health.get(bridge_name)
        return bool(h and h.available)

    def get_available_bridges(self) -> list[str]:
        """Return list of available bridge names."""
        return [
            name
            for name, h in self._health.items()
            if h.available and self._bridges.get(name, BridgeInfo(name="")).enabled
        ]

    def get_config(self, bridge_name: str) -> BridgeInfo | None:
        """Get configuration for a specific bridge."""
        return self._bridges.get(bridge_name)

    def get_global_config(self) -> dict:
        """Get global bridge manager configuration."""
        return dict(self._global_config)

    async def get_or_create_bridge(self, bridge_name: str, **overrides: Any) -> Any:
        """Get or create a bridge instance with optional setting overrides.

        Bridges are lazy-initialized and cached. Pass overrides to customize
        the bridge (e.g., model, working_dir). Passing overrides will
        recreate the bridge.
        """
        if not self._initialized:
            await self.initialize()

        info = self._bridges.get(bridge_name)
        if not info:
            raise ValueError(f"Unknown bridge: {bridge_name}")

        if not self._health.get(bridge_name, BridgeHealth()).available:
            raise RuntimeError(f"Bridge {bridge_name} is not available")

        # If overrides provided, always recreate
        if overrides or bridge_name not in self._instances:
            self._instances[bridge_name] = self._create_bridge(info, **overrides)

        return self._instances[bridge_name]

    def _create_bridge(self, info: BridgeInfo, **overrides: Any) -> Any:
        """Create a bridge instance from config + overrides."""
        merged = {**info.defaults, **overrides}

        if info.name == "claude":
            from core.claude_bridge import ClaudeBridge

            return ClaudeBridge(
                system_prompt=overrides.get("system_prompt", info.append_system_prompt),
                model=merged.get("model", ""),
                allowed_tools=overrides.get("allowed_tools", info.allowed_tools),
                output_format=merged.get("output_format", "stream-json"),
                max_turns=merged.get("max_turns", 15),
                max_budget_usd=merged.get("max_budget_usd", 5.0),
                permission_mode=merged.get("permission_mode", "bypassPermissions"),
                mcp_config=overrides.get("mcp_config", info.mcp_config),
                env_overrides=info.env,
                include_partial=merged.get("include_partial_messages", True),
            )

        elif info.name == "codex":
            from core.codex_bridge import CodexBridge

            return CodexBridge(
                model=merged.get("model", ""),
                sandbox=merged.get("sandbox", "workspace-write"),
                approval=merged.get("approval", "never"),
                working_dir=merged.get("working_dir", ""),
                skip_git_repo_check=merged.get("skip_git_repo_check", True),
                full_auto=merged.get("full_auto", True),
                reasoning_effort=merged.get("reasoning_effort", ""),
                output_schema=overrides.get("output_schema", info.output_schema),
            )

        elif info.name == "cursor":
            from core.cursor_bridge import CursorBridge

            return CursorBridge(
                model=merged.get("model", ""),
                cmd=merged.get("cmd", "agent"),
                print_mode=merged.get("print_mode", True),
                working_dir=merged.get("working_dir", ""),
            )

        elif info.name == "copilot":
            from core.copilot_bridge import CopilotBridge

            return CopilotBridge(
                model=merged.get("model", ""),
                system_prompt=overrides.get("system_prompt", info.append_system_prompt),
                autopilot=merged.get("autopilot", True),
                allow_all=merged.get("allow_all", True),
                silent=merged.get("silent", True),
            )

        elif info.name == "github":
            from core.github_cli_bridge import GitHubCliBridge

            return GitHubCliBridge(
                working_dir=merged.get("working_dir", ""),
                cache_ttl_s=merged.get("cache_ttl_s", 3600),
                auto_paginate=merged.get("paginate", True),
                env_overrides=info.env,
            )

        raise ValueError(f"Unknown bridge type: {info.name}")

    async def execute(self, bridge_name: str, prompt: str, **kwargs: Any) -> dict:
        """Execute a bridge call and return the final result.

        Returns {"ok": True, "text": "...", "meta": {...}} on success,
        or {"ok": False, "error": "..."} on failure.
        """
        start = time.monotonic()
        health = self._health.get(bridge_name, BridgeHealth())

        try:
            bridge = await self.get_or_create_bridge(bridge_name, **kwargs)
            parts: list[str] = []
            meta: dict = {}

            async for event in bridge.stream_response(prompt):
                etype = event.get("type")
                if etype == "chunk":
                    parts.append(str(event.get("data", "")))
                elif etype == "done":
                    meta = {k: v for k, v in event.items() if k != "type"}
                elif etype == "error":
                    raise RuntimeError(event.get("message", "Bridge error"))

            latency = (time.monotonic() - start) * 1000
            health.record_call(latency)

            return {"ok": True, "text": "".join(parts), "meta": meta}

        except Exception as e:
            latency = (time.monotonic() - start) * 1000
            health.record_call(latency, error=str(e))
            logger.error("BridgeManager.execute(%s) failed: %s", bridge_name, e)
            return {"ok": False, "error": str(e)}

    async def stream(
        self, bridge_name: str, prompt: str, **kwargs: Any
    ) -> AsyncGenerator[dict, None]:
        """Stream events from a bridge.

        Yields dicts with types: chunk, tool, done, error.
        """
        start = time.monotonic()
        health = self._health.get(bridge_name, BridgeHealth())

        try:
            bridge = await self.get_or_create_bridge(bridge_name, **kwargs)
            async for event in bridge.stream_response(prompt):
                yield event
                if event.get("type") == "done":
                    latency = (time.monotonic() - start) * 1000
                    health.record_call(latency)
                elif event.get("type") == "error":
                    latency = (time.monotonic() - start) * 1000
                    health.record_call(latency, error=event.get("message", ""))
        except Exception as e:
            latency = (time.monotonic() - start) * 1000
            health.record_call(latency, error=str(e))
            logger.error("BridgeManager.stream(%s) failed: %s", bridge_name, e)
            yield {"type": "error", "message": str(e)}

    async def test_bridge(self, bridge_name: str) -> dict:
        """Test a specific bridge connection.

        Returns {"ok": True, "version": "..."} or {"ok": False, "error": "..."}.
        """
        if not self._initialized:
            await self.initialize()

        info = self._bridges.get(bridge_name)
        if not info:
            return {"ok": False, "error": f"Unknown bridge: {bridge_name}"}

        try:
            bridge = await self.get_or_create_bridge(bridge_name)
            return await bridge.test_connection()
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def refresh_health(self, bridge_name: str = "") -> None:
        """Re-check health of one or all bridges."""
        if bridge_name:
            info = self._bridges.get(bridge_name)
            if info:
                await self._check_bridge(bridge_name, info)
        else:
            await self._discover_all()

    def invalidate(self, bridge_name: str) -> None:
        """Force recreation of a bridge instance on next use."""
        self._instances.pop(bridge_name, None)

    def invalidate_all(self) -> None:
        """Force recreation of all bridge instances."""
        self._instances.clear()

    async def reload_config(self) -> None:
        """Reload configuration from YAML and re-discover bridges."""
        async with self._lock:
            self._bridges.clear()
            self._health.clear()
            self._instances.clear()
            self._initialized = False
        await self.initialize()

    def update_bridge_setting(self, bridge_name: str, key: str, value: Any) -> None:
        """Update a single setting for a bridge at runtime.

        The bridge instance will be invalidated and recreated on next use.
        """
        info = self._bridges.get(bridge_name)
        if not info:
            logger.warning("Cannot update setting for unknown bridge: %s", bridge_name)
            return
        info.defaults[key] = value
        self.invalidate(bridge_name)

    def to_dict(self) -> dict:
        """Serialize manager state for API responses."""
        bridges = {}
        for name, info in self._bridges.items():
            h = self._health.get(name, BridgeHealth())
            bridges[name] = {
                "name": name,
                "type": info.type,
                "cli_name": info.cli_name,
                "description": info.description,
                "enabled": info.enabled,
                "streaming": info.streaming,
                "available": h.available,
                "healthy": h.healthy,
                "version": h.version,
                "error": h.last_error,
                "stats": {
                    "total_calls": h.total_calls,
                    "total_errors": h.total_errors,
                    "avg_latency_ms": round(h.avg_latency_ms, 1),
                },
                "defaults": dict(info.defaults),
            }
        return {
            "bridges": bridges,
            "available": self.get_available_bridges(),
            "global": dict(self._global_config),
        }
