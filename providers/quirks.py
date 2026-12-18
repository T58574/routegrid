"""Provider-specific behavior quirks and response post-processing."""

import asyncio
import logging
import re
import time
from collections import deque
from typing import Optional

from providers.base import CompletionResult

logger = logging.getLogger(__name__)


class Quirk:
    """Base class for provider-specific behavior hooks."""

    def __init__(self, config: dict):
        pass

    async def on_error(
        self, provider, error, model, formatted_msgs, kwargs
    ) -> Optional[CompletionResult]:
        """Handle a request error. Return CompletionResult to use, or None to pass to next handler."""
        return None

    def on_response(self, provider, response) -> None:
        """Post-process a successful response (track usage, parse headers)."""
        pass

    def check_available(self) -> bool:
        """Check if provider is still available (quota not exhausted)."""
        return True

    def get_quota(self) -> float:
        """Return fraction of quota used (0.0 to 1.0)."""
        return 0.0

    def has_tpm_budget(self, estimated_tokens: int) -> bool:
        """Check if estimated request fits within TPM budget."""
        return True


class ToolUseFailedRetry(Quirk):
    """Groq-specific: retry on tool_use_failed error."""

    async def on_error(
        self, provider, error, model, formatted_msgs, kwargs
    ) -> Optional[CompletionResult]:
        error_str = str(error)
        if "tool_use_failed" not in error_str:
            return None

        has_tool_results = any(m.get("role") == "tool" for m in formatted_msgs)
        if has_tool_results:
            logger.warning("tool_use_failed (has tool results), retrying without tools")
            retry_kwargs = dict(kwargs)
            retry_kwargs.pop("tools", None)
            retry_kwargs.pop("tool_choice", None)
            response = await provider.client.chat.completions.create(**retry_kwargs)
            return provider._build_result(response, model)
        else:
            from providers.base import TaskType

            task_type = getattr(provider, "_last_task_type", TaskType.CHAT)
            chain = provider.MODEL_CHAINS.get(
                task_type, provider.MODEL_CHAINS.get(TaskType.CHAT, [])
            )
            heavy_model = chain[0] if chain else None
            if (
                heavy_model
                and model != heavy_model
                and not provider._is_model_on_cooldown(heavy_model)
            ):
                logger.warning(
                    f"tool_use_failed on {model}, retrying with {heavy_model}"
                )
                retry_kwargs = dict(kwargs)
                retry_kwargs["model"] = heavy_model
                response = await provider.client.chat.completions.create(**retry_kwargs)
                return provider._build_result(response, heavy_model)

        return None


class TPMShortRetry(Quirk):
    """Groq-specific: short wait + retry on TPM 429."""

    @staticmethod
    def _parse_tpm_retry_seconds(error_msg: str) -> Optional[float]:
        if "tokens" not in error_msg.lower():
            return None
        match = re.search(
            r"try again in (\d+(?:\.\d+)?)(ms|s)", error_msg, re.IGNORECASE
        )
        if not match:
            return None
        value = float(match.group(1))
        unit = match.group(2).lower()
        return value / 1000 if unit == "ms" else value

    async def on_error(
        self, provider, error, model, formatted_msgs, kwargs
    ) -> Optional[CompletionResult]:
        error_str = str(error)
        if "429" not in error_str and "rate_limit" not in error_str.lower():
            return None

        retry_secs = self._parse_tpm_retry_seconds(error_str)
        if retry_secs is not None and retry_secs < 5.0:
            logger.info(f"Groq TPM limit, waiting {retry_secs:.1f}s and retrying")
            await asyncio.sleep(retry_secs + 0.3)
            response = await provider.client.chat.completions.create(**kwargs)
            return provider._build_result(response, model)

        return None


class DailyRequestTracker(Quirk):
    """Track daily request count; update from response headers."""

    def __init__(self, config: dict):
        self._limit: int = config.get("daily_requests", 14000)
        self._count: int = 0
        self._day_start: float = time.time()
        self._remaining: Optional[int] = None

    def _reset_if_needed(self) -> None:
        if time.time() - self._day_start >= 86400:
            self._count = 0
            self._day_start = time.time()
            self._remaining = None

    def on_response(self, provider, response) -> None:
        self._reset_if_needed()
        self._count += 1
        try:
            if hasattr(response, "_raw_response") and hasattr(
                response._raw_response, "headers"
            ):
                remaining = dict(response._raw_response.headers).get(
                    "x-ratelimit-remaining-requests"
                )
                if remaining is not None:
                    self._remaining = int(remaining)
        except (AttributeError, ValueError, TypeError):
            pass

    def check_available(self) -> bool:
        self._reset_if_needed()
        if self._remaining is not None:
            return self._remaining > 0
        return self._count < self._limit

    def get_quota(self) -> float:
        self._reset_if_needed()
        if self._remaining is not None:
            used = self._limit - self._remaining
            return max(0.0, min(1.0, used / self._limit))
        return self._count / self._limit


class DailyTokenTracker(Quirk):
    """Track daily token usage (prompt + completion)."""

    def __init__(self, config: dict):
        self._limit: int = config.get("daily_tokens", 1_000_000)
        self._tokens: int = 0
        self._day_start: float = time.time()

    def _reset_if_needed(self) -> None:
        if time.time() - self._day_start >= 86400:
            self._tokens = 0
            self._day_start = time.time()

    def on_response(self, provider, response) -> None:
        self._reset_if_needed()
        if response.usage:
            self._tokens += (response.usage.prompt_tokens or 0) + (
                response.usage.completion_tokens or 0
            )

    def check_available(self) -> bool:
        self._reset_if_needed()
        return self._tokens < self._limit

    def get_quota(self) -> float:
        self._reset_if_needed()
        return self._tokens / self._limit


class TPMTracker(Quirk):
    """Sliding 60-second window token-per-minute tracker."""

    def __init__(self, config: dict):
        self._limit: int = config.get("tpm", 6000)
        self._log: deque[tuple[float, int]] = deque()

    def _clean(self) -> None:
        cutoff = time.time() - 60
        while self._log and self._log[0][0] < cutoff:
            self._log.popleft()

    def _used(self) -> int:
        self._clean()
        return sum(t for _, t in self._log)

    def on_response(self, provider, response) -> None:
        if response.usage:
            total = (response.usage.prompt_tokens or 0) + (
                response.usage.completion_tokens or 0
            )
            self._log.append((time.time(), total))

    def has_tpm_budget(self, estimated_tokens: int) -> bool:
        used = self._used()
        remaining = self._limit - used
        has_budget = remaining >= estimated_tokens
        if not has_budget:
            logger.debug(
                f"TPM budget insufficient: {used}/{self._limit} used, need {estimated_tokens}"
            )
        return has_budget


QUIRK_REGISTRY: dict[str, type[Quirk]] = {
    "tool_use_failed_retry": ToolUseFailedRetry,
    "tpm_short_retry": TPMShortRetry,
    "daily_request_tracker": DailyRequestTracker,
    "daily_token_tracker": DailyTokenTracker,
    "tpm_tracker": TPMTracker,
}


def create_quirks(quirk_names: list[str], limits: dict) -> list[Quirk]:
    """Create quirk instances from names listed in models.yaml."""
    quirks = []
    for name in quirk_names:
        cls = QUIRK_REGISTRY.get(name)
        if cls:
            quirks.append(cls(limits))
        else:
            logger.warning(f"Unknown quirk: {name}")
    return quirks
