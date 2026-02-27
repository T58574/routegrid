import enum
import logging
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

import yaml

if TYPE_CHECKING:
    from interfaces.notifier import NotificationService

logger = logging.getLogger(__name__)


class HookEvent(enum.Enum):
    SESSION_START = "session_start"
    PRE_TOOL_USE = "pre_tool_use"
    POST_TOOL_USE = "post_tool_use"
    SESSION_END = "session_end"
    ON_ERROR = "on_error"


class HookResult:
    def __init__(self, ok: bool = True, message: str = "", block: bool = False):
        self.ok = ok
        self.message = message
        self.block = block


class BaseHook(ABC):
    name: str
    event: HookEvent
    enabled: bool = True

    @abstractmethod
    async def execute(self, context: dict) -> HookResult:
        ...


class HookManager:
    def __init__(self):
        self._hooks: dict[HookEvent, list[BaseHook]] = {e: [] for e in HookEvent}

    def register(self, hook: BaseHook) -> None:
        self._hooks[hook.event].append(hook)
        logger.debug("Registered hook '%s' for event '%s'", hook.name, hook.event.value)

    async def fire(self, event: HookEvent, context: dict) -> list[HookResult]:
        results: list[HookResult] = []
        for hook in self._hooks[event]:
            if not hook.enabled:
                continue
            try:
                result = await hook.execute(context)
            except Exception as exc:
                logger.exception("Hook '%s' raised an error: %s", hook.name, exc)
                result = HookResult(ok=False, message=str(exc))
            results.append(result)
            if event == HookEvent.PRE_TOOL_USE and result.block:
                logger.warning("Hook '%s' blocked action", hook.name)
                break
        return results

    def get_hooks_info(self) -> list[dict]:
        info = []
        for event, hooks in self._hooks.items():
            for hook in hooks:
                info.append({
                    "name": hook.name,
                    "event": event.value,
                    "enabled": hook.enabled,
                })
        return info

    def set_enabled(self, hook_name: str, enabled: bool) -> bool:
        for hooks in self._hooks.values():
            for hook in hooks:
                if hook.name == hook_name:
                    hook.enabled = enabled
                    return True
        return False

    @classmethod
    def from_yaml(cls, config_path: str, notifier: "NotificationService | None" = None, guardian=None) -> "HookManager":
        """Load HookManager with built-in hooks configured via YAML."""
        manager = cls()

        try:
            from core.builtin_hooks import (
                DangerousCommandHook, FileProtectionHook,
                SyntaxCheckHook, SessionNotifyHook, SessionStartHook,
                FileTrackingHook, GuardianHook,
            )
            _builtin_factories = {
                "dangerous_command": lambda: DangerousCommandHook(),
                "file_protection": lambda: FileProtectionHook(),
                "syntax_check": lambda: SyntaxCheckHook(),
                "session_start": lambda: SessionStartHook(),
                "session_notify": lambda: SessionNotifyHook(notifier) if notifier else None,
                "file_tracking": lambda: FileTrackingHook(guardian) if guardian else None,
                "guardian": lambda: GuardianHook(guardian) if guardian else None,
            }
        except ImportError as e:
            logger.warning("Failed to import builtin_hooks: %s — hooks disabled", e)
            _builtin_factories = {}

        try:
            with open(config_path, "r", encoding="utf-8") as f:
                config = yaml.safe_load(f) or {}
        except FileNotFoundError:
            logger.warning("hooks.yaml not found at %s, using defaults", config_path)
            config = {}

        hooks_cfg = config.get("hooks", {})

        # event key in yaml -> HookEvent
        event_map = {
            "pre_tool_use": HookEvent.PRE_TOOL_USE,
            "post_tool_use": HookEvent.POST_TOOL_USE,
            "session_start": HookEvent.SESSION_START,
            "session_end": HookEvent.SESSION_END,
            "on_error": HookEvent.ON_ERROR,
        }

        registered: set[str] = set()

        for event_key, hook_defs in hooks_cfg.items():
            if event_key not in event_map:
                logger.warning("Unknown hook event '%s' in hooks.yaml", event_key)
                continue
            for hdef in (hook_defs or []):
                name = hdef.get("name")
                enabled = hdef.get("enabled", True)
                if not name or name in registered:
                    continue
                factory = _builtin_factories.get(name)
                if factory is None:
                    logger.warning("Unknown built-in hook '%s' in hooks.yaml", name)
                    continue
                hook = factory()
                if hook is None:
                    logger.debug("Hook '%s' skipped (missing dependency)", name)
                    continue
                hook.enabled = enabled
                manager.register(hook)
                registered.add(name)

        return manager
