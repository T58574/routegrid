import enum
import importlib.util
import logging
import os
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
    PRE_LLM_CALL = "pre_llm_call"
    POST_LLM_CALL = "post_llm_call"
    ON_PROVIDER_SWITCH = "on_provider_switch"
    ON_DEGRADATION = "on_degradation"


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
    async def execute(self, context: dict) -> HookResult: ...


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
            if (
                event in (HookEvent.PRE_TOOL_USE, HookEvent.PRE_LLM_CALL)
                and result.block
            ):
                logger.warning("Hook '%s' blocked action", hook.name)
                break
        return results

    def get_hooks_info(self) -> list[dict]:
        info = []
        for event, hooks in self._hooks.items():
            for hook in hooks:
                info.append(
                    {
                        "name": hook.name,
                        "event": event.value,
                        "enabled": hook.enabled,
                    }
                )
        return info

    def set_enabled(self, hook_name: str, enabled: bool) -> bool:
        for hooks in self._hooks.values():
            for hook in hooks:
                if hook.name == hook_name:
                    hook.enabled = enabled
                    return True
        return False

    def _load_custom_hooks(self, custom_dir: str, yaml_overrides: dict) -> int:
        """Auto-discover and load custom hooks from a directory.

        Each .py file (except those starting with _) must define a class
        named `Hook` extending BaseHook with `name` and `event` attributes.

        Returns number of hooks loaded.
        """
        if not os.path.isdir(custom_dir):
            return 0

        loaded = 0
        existing_names = {h.name for hooks in self._hooks.values() for h in hooks}

        for filename in sorted(os.listdir(custom_dir)):
            if not filename.endswith(".py") or filename.startswith("_"):
                continue

            filepath = os.path.join(custom_dir, filename)
            module_name = f"custom_hook_{filename[:-3]}"

            try:
                spec = importlib.util.spec_from_file_location(module_name, filepath)
                if spec is None or spec.loader is None:
                    continue
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)

                hook_cls = getattr(module, "Hook", None)
                if hook_cls is None:
                    logger.warning(
                        "Custom hook %s: no 'Hook' class found, skipping", filename
                    )
                    continue

                if not (isinstance(hook_cls, type) and issubclass(hook_cls, BaseHook)):
                    logger.warning(
                        "Custom hook %s: Hook class must extend BaseHook", filename
                    )
                    continue

                hook = hook_cls()

                if not hasattr(hook, "name") or not hasattr(hook, "event"):
                    logger.warning(
                        "Custom hook %s: missing 'name' or 'event' attribute", filename
                    )
                    continue

                if hook.name in existing_names:
                    logger.warning(
                        "Custom hook %s: name '%s' already registered, skipping",
                        filename,
                        hook.name,
                    )
                    continue

                # Apply enabled override from hooks.yaml
                if hook.name in yaml_overrides:
                    hook.enabled = yaml_overrides[hook.name]

                self.register(hook)
                existing_names.add(hook.name)
                loaded += 1
                logger.info("Loaded custom hook '%s' from %s", hook.name, filename)

            except Exception as e:
                logger.error("Failed to load custom hook %s: %s", filename, e)

        return loaded

    @classmethod
    def from_yaml(
        cls,
        config_path: str,
        notifier: "NotificationService | None" = None,
        guardian=None,
    ) -> "HookManager":
        """Load HookManager with built-in hooks configured via YAML."""
        manager = cls()

        try:
            from core.builtin_hooks import (
                DangerousCommandHook,
                FileProtectionHook,
                SyntaxCheckHook,
                SessionNotifyHook,
                SessionStartHook,
                FileTrackingHook,
                GuardianHook,
                LLMCallLogHook,
                BudgetGuardHook,
                PromptGuardHook,
                ProviderHealthHook,
                ErrorTrackingHook,
            )

            _builtin_factories = {
                "dangerous_command": lambda: DangerousCommandHook(),
                "file_protection": lambda: FileProtectionHook(),
                "syntax_check": lambda: SyntaxCheckHook(),
                "session_start": lambda: SessionStartHook(),
                "session_notify": lambda: (
                    SessionNotifyHook(notifier) if notifier else None
                ),
                "file_tracking": lambda: (
                    FileTrackingHook(guardian) if guardian else None
                ),
                "guardian": lambda: GuardianHook(guardian) if guardian else None,
                "llm_call_log": lambda: LLMCallLogHook(),
                "budget_guard": lambda: BudgetGuardHook(),
                "prompt_guard": lambda: PromptGuardHook(),
                "provider_health": lambda: ProviderHealthHook(),
                "error_tracking": lambda: ErrorTrackingHook(),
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
            "pre_llm_call": HookEvent.PRE_LLM_CALL,
            "post_llm_call": HookEvent.POST_LLM_CALL,
            "on_provider_switch": HookEvent.ON_PROVIDER_SWITCH,
        }

        registered: set[str] = set()

        for event_key, hook_defs in hooks_cfg.items():
            if event_key not in event_map:
                logger.warning("Unknown hook event '%s' in hooks.yaml", event_key)
                continue
            for hdef in hook_defs or []:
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

        # Auto-discover custom hooks from data/custom_hooks/
        custom_dir = os.path.join(os.path.dirname(config_path), "custom_hooks")
        # Build yaml overrides: {hook_name: enabled_bool} from all events
        yaml_overrides: dict[str, bool] = {}
        for _event_key, hdefs in hooks_cfg.items():
            for hdef in hdefs or []:
                n = hdef.get("name")
                if n:
                    yaml_overrides[n] = hdef.get("enabled", True)
        custom_count = manager._load_custom_hooks(custom_dir, yaml_overrides)
        if custom_count:
            logger.info("Loaded %d custom hook(s) from %s", custom_count, custom_dir)

        return manager
