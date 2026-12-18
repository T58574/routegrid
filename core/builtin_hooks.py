import logging
import os
import py_compile
import re
import time

from core.hooks import BaseHook, HookEvent, HookResult

logger = logging.getLogger(__name__)

_DESTRUCTIVE_VERBS = r"(?:rm\s|del\s|erase\s|rmdir\s|Remove-Item|>>\s*|>\s*)"
_PROTECTED_NAMES = r"(?:nexus\.db|\.env|models\.yaml|config\.py|main\.py)"
_DANGEROUS_PATTERNS = [
    r"rm\s+(-\w+\s+)*[./]",  # rm [-flags] starting from / or .
    r"del\s+/[sS]",  # del /s (recursive delete on Windows)
    r"rmdir\s+/[sS]",  # rmdir /s
    _DESTRUCTIVE_VERBS + r".*" + _PROTECTED_NAMES,  # destructive verb + protected file
]
_PROTECTED_FILES = {".env", "data/nexus.db"}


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
                    return HookResult(
                        block=True, message=f"Blocked dangerous command: {cmd[:80]}"
                    )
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


# ---------------------------------------------------------------------------
# New hooks: LLM call lifecycle, budget, provider health, error tracking
# ---------------------------------------------------------------------------


class LLMCallLogHook(BaseHook):
    """Logs every LLM API call with provider, model, tokens, latency, cost."""

    name = "llm_call_log"
    event = HookEvent.POST_LLM_CALL

    async def execute(self, context: dict) -> HookResult:
        try:
            from memory.llm_calls import record_llm_call

            backend = context.get("backend", "") or context.get("provider", "?")
            provider = context.get("provider", "?")
            model = context.get("model", "?")
            purpose = context.get("purpose", "chat")
            status = context.get("status", "success")
            session_id = context.get("session_id", "")
            run_id = context.get("run_id", "")
            request_id = context.get("request_id", "")
            input_tokens = context.get("input_tokens", 0)
            output_tokens = context.get("output_tokens", 0)
            latency = context.get("latency_ms", 0)
            cost = context.get("cost_usd", 0.0)
            error = context.get("error", "")
            prompt_hash = context.get("prompt_hash", "")
            response_hash = context.get("response_hash", "")
            await record_llm_call(
                session_id=session_id,
                run_id=run_id,
                request_id=request_id,
                purpose=purpose,
                backend=backend,
                provider=provider,
                model=model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                latency_ms=latency,
                status=status,
                error=error,
                prompt_hash=prompt_hash,
                response_hash=response_hash,
            )
            logger.info(
                "LLM call[%s]: %s/%s | purpose=%s | session=%s | run=%s | request=%s | %d+%d tokens | %.0fms | $%.4f",
                status,
                provider,
                model,
                purpose,
                session_id or "-",
                run_id or "-",
                request_id or "-",
                input_tokens,
                output_tokens,
                latency,
                cost,
            )
        except Exception as e:
            logger.warning(f"LLMCallLogHook error: {e}")
        return HookResult()


class BudgetGuardHook(BaseHook):
    """Warns when session or daily cost exceeds configured threshold."""

    name = "budget_guard"
    event = HookEvent.POST_LLM_CALL

    def __init__(self):
        self._session_cost: float = 0.0
        self._warned_session: bool = False
        self._warned_daily: bool = False

    async def execute(self, context: dict) -> HookResult:
        try:
            cost = context.get("cost_usd", 0.0)
            self._session_cost += cost

            # Session budget warning (default $2)
            session_limit = float(os.environ.get("NEXUS_SESSION_BUDGET", "2.0"))
            if self._session_cost > session_limit and not self._warned_session:
                self._warned_session = True
                logger.warning(
                    "Session cost $%.2f exceeds budget $%.2f",
                    self._session_cost,
                    session_limit,
                )
                return HookResult(
                    message=f"Budget warning: session cost ${self._session_cost:.2f} exceeds ${session_limit:.2f}"
                )

            # Daily budget check (from DB if available)
            if not self._warned_daily and self._session_cost > session_limit * 2:
                try:
                    from memory.budget import get_daily_total

                    daily_total = await get_daily_total()
                    daily_limit = float(os.environ.get("NEXUS_DAILY_BUDGET", "10.0"))
                    if daily_total > daily_limit:
                        self._warned_daily = True
                        logger.warning(
                            "Daily cost $%.2f exceeds budget $%.2f",
                            daily_total,
                            daily_limit,
                        )
                        return HookResult(
                            message=f"Budget warning: daily cost ${daily_total:.2f} exceeds ${daily_limit:.2f}"
                        )
                except Exception:
                    pass  # budget module may not exist
        except Exception as e:
            logger.warning(f"BudgetGuardHook error: {e}")
        return HookResult()


class PromptGuardHook(BaseHook):
    """Warns when prompt size is unusually large (potential context bloat)."""

    name = "prompt_guard"
    event = HookEvent.PRE_LLM_CALL

    # Approximate token count from message count (rough heuristic)
    MAX_MESSAGES = 100
    MAX_ESTIMATED_CHARS = 500_000  # ~125k tokens

    async def execute(self, context: dict) -> HookResult:
        try:
            message_count = context.get("message_count", 0)
            estimated_chars = context.get("estimated_chars", 0)

            if estimated_chars > self.MAX_ESTIMATED_CHARS:
                logger.warning(
                    "Large prompt: ~%dk chars (%d messages) to %s/%s",
                    estimated_chars // 1000,
                    message_count,
                    context.get("provider", "?"),
                    context.get("model", "?"),
                )
                return HookResult(
                    message=f"Large prompt warning: ~{estimated_chars // 1000}k chars"
                )

            if message_count > self.MAX_MESSAGES:
                logger.warning(
                    "Many messages: %d messages to %s/%s",
                    message_count,
                    context.get("provider", "?"),
                    context.get("model", "?"),
                )
        except Exception as e:
            logger.warning(f"PromptGuardHook error: {e}")
        return HookResult()


class ProviderHealthHook(BaseHook):
    """Logs provider failover events for monitoring."""

    name = "provider_health"
    event = HookEvent.ON_PROVIDER_SWITCH

    def __init__(self):
        self._switches: list[dict] = []

    async def execute(self, context: dict) -> HookResult:
        try:
            from_prov = context.get("from_provider", "?")
            to_prov = context.get("to_provider", "?")
            to_model = context.get("to_model", "?")
            reason = context.get("reason", "error")

            self._switches.append(
                {
                    "ts": time.time(),
                    "from": from_prov,
                    "to": to_prov,
                    "reason": reason,
                }
            )
            # Keep only last 50
            if len(self._switches) > 50:
                self._switches = self._switches[-50:]

            logger.warning(
                "Provider switch: %s -> %s/%s (reason: %s)",
                from_prov,
                to_prov,
                to_model,
                reason,
            )
        except Exception as e:
            logger.warning(f"ProviderHealthHook error: {e}")
        return HookResult()


class ErrorTrackingHook(BaseHook):
    """Tracks errors and detects repeated failure patterns."""

    name = "error_tracking"
    event = HookEvent.ON_ERROR

    def __init__(self):
        self._errors: list[dict] = []

    async def execute(self, context: dict) -> HookResult:
        try:
            source = context.get("source", "unknown")
            error = context.get("error", "")
            provider = context.get("provider", "")

            self._errors.append(
                {
                    "ts": time.time(),
                    "source": source,
                    "error": str(error)[:200],
                    "provider": provider,
                }
            )
            # Keep only last 100
            if len(self._errors) > 100:
                self._errors = self._errors[-100:]

            # Detect repeated failures (3+ same source in last minute)
            recent = [
                e
                for e in self._errors
                if time.time() - e["ts"] < 60 and e["source"] == source
            ]
            if len(recent) >= 3:
                logger.error(
                    "Repeated failures from %s: %d errors in last minute",
                    source,
                    len(recent),
                )
                return HookResult(
                    message=f"Repeated failures from {source}: {len(recent)} errors in 60s"
                )

            logger.warning("Error tracked: [%s] %s", source, str(error)[:100])
        except Exception as e:
            logger.warning(f"ErrorTrackingHook error: {e}")
        return HookResult()
