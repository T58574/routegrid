"""Base provider interface, common types, and retry utilities."""

import asyncio
import logging
import time
from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from typing import AsyncGenerator, Optional

logger = logging.getLogger(__name__)

# Transient error patterns that warrant retry (case-insensitive)
_TRANSIENT_PATTERNS = (
    "connection",
    "timeout",
    "502",
    "503",
    "overloaded",
    "temporarily",
)


def _is_transient(error: Exception) -> bool:
    """Check if an error is transient and worth retrying."""
    msg = str(error).lower()
    return any(p in msg for p in _TRANSIENT_PATTERNS)


async def retry_transient(coro_factory, max_retries: int = 1, base_delay: float = 1.0):
    """Retry a coroutine on transient errors with exponential backoff.

    coro_factory: callable that returns a new coroutine each call.
    """
    last_err = None
    for attempt in range(max_retries + 1):
        try:
            return await coro_factory()
        except Exception as e:
            last_err = e
            if attempt < max_retries and _is_transient(e):
                delay = base_delay * (2**attempt)
                logger.info(
                    "Transient error, retry %d/%d in %.1fs: %s",
                    attempt + 1,
                    max_retries,
                    delay,
                    e,
                )
                await asyncio.sleep(delay)
            else:
                raise
    raise last_err  # unreachable but satisfies type checker


class TaskType(Enum):
    CHAT = "chat"
    REASONING = "reasoning"
    CODING = "coding"
    VISION = "vision"


@dataclass
class Message:
    role: str  # "system", "user", "assistant", "tool"
    content: str | list  # str or list for multimodal
    tool_calls: list = field(default_factory=list)
    tool_call_id: str = ""


@dataclass
class CompletionResult:
    content: str
    tool_calls: list = field(default_factory=list)
    provider: str = ""
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0


def content_to_str(content: str | list) -> str:
    """Extract text from multimodal content list. Returns str as-is."""
    if isinstance(content, str):
        return content
    # content is a list of parts like [{"type": "text", "text": "..."}, {"type": "image_url", ...}]
    texts = []
    for part in content:
        if isinstance(part, dict) and part.get("type") == "text":
            texts.append(part.get("text", ""))
        elif isinstance(part, str):
            texts.append(part)
    return "\n".join(texts) if texts else ""


class BaseProvider(ABC):
    name: str = ""
    supports_streaming: bool = False
    supports_tools: bool = True
    model_tiers: dict[str, int] = {}
    model_metadata: dict[str, dict] = {}
    model_contexts: dict[str, int] = {}

    @abstractmethod
    async def complete(
        self,
        messages: list[Message],
        model: str,
        tools: Optional[list] = None,
        stream: bool = False,
    ) -> CompletionResult:
        pass

    async def stream(
        self,
        messages: list[Message],
        model: str,
        tools: Optional[list] = None,
    ) -> AsyncGenerator[str, None]:
        """Yield text chunks as they arrive from the provider.

        Default implementation falls back to complete() and yields the full result.
        Override in providers that support true streaming.
        """
        result = await self.complete(messages, model, tools=tools)
        if result.content:
            yield result.content

    @abstractmethod
    def is_available(self) -> bool:
        """Check if provider has quota remaining."""
        pass

    def get_model_for_task(
        self,
        task_type: TaskType,
        light: bool = False,
        max_tier: int = 3,
        required_capabilities: list[str] | None = None,
    ) -> str:
        """Return best available model from MODEL_CHAINS for given task type.

        Walks the chain in priority order, skipping models on per-model cooldown,
        models exceeding max_tier (1=best only, 2=medium+, 3=any), and models
        missing required_capabilities (empty list or None = no filter).
        Stores task_type/light for _get_next_model() calls during complete() retries.
        """
        self._last_task_type = task_type
        self._last_light = light
        chains = (
            getattr(self, "MODEL_CHAINS_LIGHT", None)
            if light
            else getattr(self, "MODEL_CHAINS", None)
        )
        if not chains:
            return ""
        chain = chains.get(task_type, chains.get(TaskType.CHAT, []))
        now = time.time()
        cooldowns = getattr(self, "_mcooldowns", {})
        model_tiers = getattr(self, "model_tiers", {})
        caps_required = set(required_capabilities) if required_capabilities else set()

        def _has_capabilities(model: str) -> bool:
            if not caps_required:
                return True
            model_caps = self.get_model_capabilities(model)
            return caps_required.issubset(model_caps)

        for model in chain:
            if (
                cooldowns.get(model, 0) < now
                and model_tiers.get(model, 2) <= max_tier
                and _has_capabilities(model)
            ):
                return model
        # Fallback: ignore tier ONLY when no tier constraint (max_tier=3)
        # When max_tier < 3, return "" to let router escalate to next tier
        if max_tier >= 3:
            for model in chain:
                if cooldowns.get(model, 0) < now and _has_capabilities(model):
                    return model
            return chain[0] if chain else ""
        return ""

    def _set_model_cooldown(self, model: str, seconds: float) -> None:
        """Set per-model cooldown (not provider-level)."""
        if not hasattr(self, "_mcooldowns"):
            self._mcooldowns: dict[str, float] = {}
        self._mcooldowns[model] = time.time() + seconds
        logger.info(f"{self.name}: model {model} on cooldown for {seconds}s")

    def _is_model_on_cooldown(self, model: str) -> bool:
        cooldowns = getattr(self, "_mcooldowns", {})
        return time.time() < cooldowns.get(model, 0)

    def _get_next_model(self, current_model: str) -> str | None:
        """Get next available model in chain after current_model."""
        task_type = getattr(self, "_last_task_type", TaskType.CHAT)
        light = getattr(self, "_last_light", False)
        chains = (
            getattr(self, "MODEL_CHAINS_LIGHT", None)
            if light
            else getattr(self, "MODEL_CHAINS", None)
        )
        if not chains:
            return None
        chain = chains.get(task_type, chains.get(TaskType.CHAT, []))
        found_current = False
        now = time.time()
        cooldowns = getattr(self, "_mcooldowns", {})
        for model in chain:
            if model == current_model:
                found_current = True
                continue
            if found_current and cooldowns.get(model, 0) < now:
                return model
        return None

    def get_model_context_window(self, model: str) -> int:
        """Return context window size for given model (default 8192)."""
        model_contexts = getattr(self, "model_contexts", {})
        ctx = model_contexts.get(model)
        if isinstance(ctx, (int, float)) and int(ctx) > 0:
            return int(ctx)
        model_metadata = getattr(self, "model_metadata", {})
        return model_metadata.get(model, {}).get("context_window", 8192)

<<<<<<< HEAD
    def get_model_capabilities(self, model: str) -> set[str]:
        """Return inferred capabilities for a model.

        Priority:
        1) Explicit model_metadata.capabilities (legacy support)
        2) Inferred from task-chain membership + provider tool support
        """
        model_metadata = getattr(self, "model_metadata", {})
        explicit = (model_metadata.get(model) or {}).get("capabilities")
        if isinstance(explicit, list) and explicit:
            return set(str(x) for x in explicit if isinstance(x, str))

        caps: set[str] = set()
        for chains in (
            getattr(self, "MODEL_CHAINS", {}) or {},
            getattr(self, "MODEL_CHAINS_LIGHT", {}) or {},
        ):
            for task_type, models in chains.items():
                if model not in (models or []):
                    continue
                task_name = getattr(task_type, "value", str(task_type))
                if task_name in {"chat", "coding", "reasoning", "vision"}:
                    caps.add(task_name)
        if getattr(self, "supports_tools", False):
            caps.add("tools")
        return caps
=======
    def _get_effective_model_limits(self, model: str) -> dict[str, int]:
        """Merge provider-level defaults with per-model limit overrides."""
        model_metadata = getattr(self, "model_metadata", {})
        meta = model_metadata.get(model, {}) or {}
        provider_limits = getattr(self, "limits", {}) or {}

        merged = {
            "requests_per_minute": provider_limits.get("rpm"),
            "requests_per_day": provider_limits.get("daily_requests"),
            "tokens_per_minute": provider_limits.get("tpm"),
            "tokens_per_day": provider_limits.get("daily_tokens"),
        }
        for key in merged:
            if meta.get(key) is not None:
                merged[key] = meta.get(key)
        return {k: int(v) for k, v in merged.items() if isinstance(v, (int, float)) and v > 0}

    def _estimate_tokens_from_messages(self, messages: list[Message]) -> int:
        """Cheap fallback estimate when provider doesn't return usage."""
        chars = sum(len(content_to_str(m.content)) for m in messages)
        return max(1, chars // 4) if chars else 0

    def _estimate_tokens_from_text(self, text: str) -> int:
        if not text:
            return 0
        return max(1, len(text) // 4)

    def _ensure_model_limit_state(self) -> None:
        if not hasattr(self, "_model_request_logs"):
            self._model_request_logs: dict[str, deque[float]] = {}
        if not hasattr(self, "_model_token_logs"):
            self._model_token_logs: dict[str, deque[tuple[float, int]]] = {}
        if not hasattr(self, "_model_daily_requests"):
            self._model_daily_requests: dict[str, int] = {}
        if not hasattr(self, "_model_daily_tokens"):
            self._model_daily_tokens: dict[str, int] = {}
        if not hasattr(self, "_model_day_bucket"):
            self._model_day_bucket = int(time.time() // 86400)

    def _reset_model_day_counters_if_needed(self) -> None:
        self._ensure_model_limit_state()
        day_bucket = int(time.time() // 86400)
        if self._model_day_bucket != day_bucket:
            self._model_daily_requests.clear()
            self._model_daily_tokens.clear()
            self._model_day_bucket = day_bucket

    def _clean_model_limit_logs(self, model: str) -> None:
        self._ensure_model_limit_state()
        cutoff = time.time() - 60
        req_log = self._model_request_logs.setdefault(model, deque())
        while req_log and req_log[0] < cutoff:
            req_log.popleft()
        tok_log = self._model_token_logs.setdefault(model, deque())
        while tok_log and tok_log[0][0] < cutoff:
            tok_log.popleft()

    def has_model_budget(self, model: str, estimated_tokens: int = 0) -> bool:
        """Check local per-model RPM/RPD/TPM/TPD budget."""
        limits = self._get_effective_model_limits(model)
        if not limits:
            return True

        self._reset_model_day_counters_if_needed()
        self._clean_model_limit_logs(model)

        if "requests_per_minute" in limits:
            if len(self._model_request_logs.get(model, ())) >= limits["requests_per_minute"]:
                return False
        if "requests_per_day" in limits:
            if self._model_daily_requests.get(model, 0) >= limits["requests_per_day"]:
                return False
        if "tokens_per_minute" in limits:
            used_tpm = sum(t for _, t in self._model_token_logs.get(model, ()))
            if used_tpm + max(0, estimated_tokens) > limits["tokens_per_minute"]:
                return False
        if "tokens_per_day" in limits:
            used_tpd = self._model_daily_tokens.get(model, 0)
            if used_tpd + max(0, estimated_tokens) > limits["tokens_per_day"]:
                return False
        return True

    def record_model_usage(
        self,
        model: str,
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> None:
        """Record a successful model call for local proactive rate limiting."""
        if not model:
            return
        limits = self._get_effective_model_limits(model)
        if not limits:
            return

        self._reset_model_day_counters_if_needed()
        self._clean_model_limit_logs(model)

        now = time.time()
        self._model_request_logs.setdefault(model, deque()).append(now)
        self._model_daily_requests[model] = self._model_daily_requests.get(model, 0) + 1

        total_tokens = max(0, input_tokens) + max(0, output_tokens)
        if total_tokens > 0:
            self._model_token_logs.setdefault(model, deque()).append((now, total_tokens))
            self._model_daily_tokens[model] = self._model_daily_tokens.get(model, 0) + total_tokens

    def get_model_quota_percent(self, model: str) -> float:
        """Return max local quota utilization for a model across configured limits."""
        limits = self._get_effective_model_limits(model)
        if not limits:
            return 0.0

        self._reset_model_day_counters_if_needed()
        self._clean_model_limit_logs(model)

        fractions: list[float] = []
        if "requests_per_minute" in limits:
            fractions.append(
                len(self._model_request_logs.get(model, ())) / limits["requests_per_minute"]
            )
        if "requests_per_day" in limits:
            fractions.append(
                self._model_daily_requests.get(model, 0) / limits["requests_per_day"]
            )
        if "tokens_per_minute" in limits:
            used_tpm = sum(t for _, t in self._model_token_logs.get(model, ()))
            fractions.append(used_tpm / limits["tokens_per_minute"])
        if "tokens_per_day" in limits:
            fractions.append(
                self._model_daily_tokens.get(model, 0) / limits["tokens_per_day"]
            )
        return max(fractions) if fractions else 0.0
>>>>>>> 8108ea81a5fbd8a5342420f5bbdf30c9e1d24cd2

    def get_quota_percent(self) -> float:
        """Return fraction of daily quota used (0.0 to 1.0). 0.0 = fresh, 1.0 = exhausted."""
        return 0.0

    def has_tpm_budget(self, estimated_tokens: int = 3000) -> bool:
        """Check if provider has enough tokens-per-minute budget for a request.

        Returns True by default — override in providers with tight TPM limits.
        """
        return True

    async def health_check(self) -> dict:
        """Check if provider API is reachable. Override for provider-specific checks."""
        return {"ok": self.is_available(), "latency_ms": 0, "error": None}
