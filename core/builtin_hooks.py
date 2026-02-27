import logging
import py_compile
import re

from core.hooks import BaseHook, HookEvent, HookResult

logger = logging.getLogger(__name__)

_DESTRUCTIVE_VERBS = r"(?:rm\s|del\s|erase\s|rmdir\s|Remove-Item|>>\s*|>\s*)"
_PROTECTED_NAMES = r"(?:nexus\.db|\.env|models\.yaml|config\.py|main\.py)"
_DANGEROUS_PATTERNS = [
    r"rm\s+(-\w+\s+)*[./]",         # rm [-flags] starting from / or .
    r"del\s+/[sS]",                  # del /s (recursive delete on Windows)
    r"rmdir\s+/[sS]",               # rmdir /s
    _DESTRUCTIVE_VERBS + r".*" + _PROTECTED_NAMES,  # destructive verb + protected file
]
_PROTECTED_FILES = {".env", "data/nexus.db", "data/models.yaml"}


class SyntaxCheckHook(BaseHook):
    name = "syntax_check"
    event = HookEvent.POST_TOOL_USE

    async def execute(self, context: dict) -> HookResult:
        try:
            if context.get("tool_name") != "edit_file":
                return HookResult()
            path = context.get("tool_args", {}).get("path", "")
            if not path.endswith(".py"):
                return HookResult()
            try:
                py_compile.compile(path, doraise=True)
            except py_compile.PyCompileError as e:
                return HookResult(ok=False, message=f"Syntax error in {path}: {e}")
        except Exception as e:
            logger.warning(f"SyntaxCheckHook error: {e}")
            return HookResult(ok=False)
        return HookResult()


class DangerousCommandHook(BaseHook):
    name = "dangerous_command"
    event = HookEvent.PRE_TOOL_USE

    async def execute(self, context: dict) -> HookResult:
        try:
            if context.get("tool_name") != "execute_shell":
                return HookResult()
            cmd = context.get("tool_args", {}).get("command", "")
            for pattern in _DANGEROUS_PATTERNS:
                if re.search(pattern, cmd):
                    return HookResult(block=True, message=f"Blocked dangerous command: {cmd[:80]}")
        except Exception as e:
            logger.warning(f"DangerousCommandHook error: {e}")
            return HookResult(ok=False)
        return HookResult()


class FileProtectionHook(BaseHook):
    name = "file_protection"
    event = HookEvent.PRE_TOOL_USE

    async def execute(self, context: dict) -> HookResult:
        try:
            tool = context.get("tool_name", "")
            if tool not in ("edit_file", "delete_file", "create_file"):
                return HookResult()
            path = context.get("tool_args", {}).get("path", "").replace("\\", "/")
            for protected in _PROTECTED_FILES:
                if path.endswith(protected):
                    return HookResult(block=True, message=f"Protected file: {path}")
        except Exception as e:
            logger.warning(f"FileProtectionHook error: {e}")
            return HookResult(ok=False)
        return HookResult()


class SessionNotifyHook(BaseHook):
    name = "session_notify"
    event = HookEvent.SESSION_END

    def __init__(self, notifier):
        self.notifier = notifier

    async def execute(self, context: dict) -> HookResult:
        try:
            stats = context.get("stats", {})
            elapsed = stats.get("elapsed", 0)
            if elapsed < 10:
                return HookResult()
            if elapsed > 30:
                # Long session: notify both WebSocket and Telegram
                await self.notifier.send("NEXUS: processing complete")
            else:
                # Short session: WebSocket only
                await self.notifier.send_web_only("Processing complete")
        except Exception as e:
            logger.warning(f"SessionNotifyHook error: {e}")
            return HookResult(ok=False)
        return HookResult()


class SessionStartHook(BaseHook):
    name = "session_start"
    event = HookEvent.SESSION_START

    async def execute(self, context: dict) -> HookResult:
        try:
            session_id = context.get("session_id", "?")
            logger.info(f"Session started: {session_id}")
        except Exception as e:
            logger.warning(f"SessionStartHook error: {e}")
            return HookResult(ok=False)
        return HookResult()


class FileTrackingHook(BaseHook):
    """Tracks file modifications within the NEXUS project for Guardian validation."""
    name = "file_tracking"
    event = HookEvent.POST_TOOL_USE

    def __init__(self, guardian):
        self.guardian = guardian

    async def execute(self, context: dict) -> HookResult:
        try:
            if context.get("tool_name") != "edit_file":
                return HookResult()
            path = context.get("tool_args", {}).get("path", "")
            result = context.get("tool_result", "")
            if not path or result.startswith("Error"):
                return HookResult()
            self.guardian.track_file(path)
        except Exception as e:
            logger.warning(f"FileTrackingHook error: {e}")
        return HookResult()


class GuardianHook(BaseHook):
    """Runs Guardian validation + auto-commit at session end."""
    name = "guardian"
    event = HookEvent.SESSION_END

    def __init__(self, guardian):
        self.guardian = guardian

    async def execute(self, context: dict) -> HookResult:
        try:
            if not self.guardian.has_changes():
                return HookResult()
            report = await self.guardian.run()
            self.guardian.reset()
            return HookResult(message=report)
        except Exception as e:
            logger.warning(f"GuardianHook error: {e}")
            self.guardian.reset()
            return HookResult(ok=False, message=str(e))
