import logging
import time
from typing import Optional
from providers.base import BaseProvider, TaskType, CompletionResult, Message

logger = logging.getLogger(__name__)

# Quota thresholds for switching to light models
QUOTA_LIGHT_THRESHOLD = 0.7   # >70% used → prefer light models
QUOTA_CRITICAL_THRESHOLD = 0.9  # >90% used → force light models, deprioritize provider

# Default cooldown durations
COOLDOWN_TPM = 3.0      # TPM 429 — short wait, resets every minute
COOLDOWN_RATE_LIMIT = 60.0  # RPM/RPD 429 — standard cooldown
COOLDOWN_ERROR = 30.0    # Other errors


class ProviderRouter:
    """Routes requests to the best available provider based on task type, rate limits, and quota."""

    def __init__(
        self,
        routing_table: dict[TaskType, list[str]] | None = None,
        routing_table_light: dict[TaskType, list[str]] | None = None,
    ):
        self.providers: dict[str, BaseProvider] = {}
        self.cooldowns: dict[str, float] = {}  # provider -> timestamp when available
        self.ROUTING_TABLE: dict[TaskType, list[str]] = routing_table or {
            TaskType.CHAT: ["groq", "cerebras", "openrouter", "gemini"],
            TaskType.CODING: ["cerebras", "groq", "openrouter", "gemini"],
            TaskType.REASONING: ["cerebras", "groq", "openrouter", "gemini"],
            TaskType.VISION: ["gemini", "groq"],
            TaskType.STT: ["groq"],
        }
        self.ROUTING_TABLE_LIGHT: dict[TaskType, list[str]] = routing_table_light or {
            TaskType.CHAT: ["cerebras", "groq", "openrouter", "gemini"],
            TaskType.CODING: ["cerebras", "groq", "openrouter", "gemini"],
            TaskType.REASONING: ["groq", "cerebras", "openrouter", "gemini"],
            TaskType.VISION: ["gemini", "groq"],
            TaskType.STT: ["groq"],
        }

    def register(self, provider: BaseProvider) -> None:
        self.providers[provider.name] = provider
        logger.info(f"Registered provider: {provider.name}")

    def update_config(
        self,
        routing_table: dict[TaskType, list[str]],
        routing_table_light: dict[TaskType, list[str]],
    ) -> None:
        self.ROUTING_TABLE = routing_table
        self.ROUTING_TABLE_LIGHT = routing_table_light
        self.cooldowns.clear()
        logger.info("Router config updated")

    def set_cooldown(self, provider_name: str, seconds: float = COOLDOWN_RATE_LIMIT) -> None:
        """Set a rate-limit cooldown for a provider."""
        if provider_name not in self.providers:
            logger.warning(f"set_cooldown called for unknown provider: {provider_name}")
        self.cooldowns[provider_name] = time.time() + seconds
        logger.warning(f"Provider {provider_name} on cooldown for {seconds}s")

    def _is_on_cooldown(self, provider_name: str) -> bool:
        deadline = self.cooldowns.get(provider_name, 0)
        return time.time() < deadline

    def select_provider(
        self,
        task_type: TaskType,
        prefer_light: bool = False,
        estimated_tokens: int = 0,
        needs_tools: bool = False,
        max_tier: int = 3,
    ) -> Optional[tuple[BaseProvider, str]]:
        """Select best provider + model for the given task type.

        prefer_light=True uses ROUTING_TABLE_LIGHT (Gemini/Cerebras first).
        estimated_tokens: rough token estimate for TPM budget check.
        needs_tools=True skips providers where supports_tools is False.

        Returns (provider, model) or None if no provider is available.
        """
        table = self.ROUTING_TABLE_LIGHT if prefer_light else self.ROUTING_TABLE
        candidates = table.get(task_type, table[TaskType.CHAT])

        for name in candidates:
            provider = self.providers.get(name)
            if not provider or not provider.is_available() or self._is_on_cooldown(name):
                continue
            if needs_tools and not provider.supports_tools:
                logger.debug(f"Skipping {name} (no tool support)")
                continue

            # Determine if we should use light model
            quota = provider.get_quota_percent()
            use_light = prefer_light or quota >= QUOTA_LIGHT_THRESHOLD

            # Skip providers with critical quota — try next provider first
            if quota >= QUOTA_CRITICAL_THRESHOLD:
                logger.info(f"Skipping {name} (quota {quota:.0%}), trying next provider")
                continue

            # Check TPM budget if estimate provided
            if estimated_tokens > 0 and not provider.has_tpm_budget(estimated_tokens):
                logger.info(f"Skipping {name} (TPM budget insufficient for ~{estimated_tokens} tokens)")
                continue

            model = provider.get_model_for_task(task_type, light=use_light, max_tier=max_tier)
            if not model:
                continue
            tier = "light" if use_light else "heavy"
            logger.debug(f"Selected {name}/{model} ({tier}, quota {quota:.0%}) for {task_type.value}")
            return provider, model

        # Fallback: try any provider with remaining quota (even critical), ignore TPM
        for name in candidates:
            provider = self.providers.get(name)
            if not provider or not provider.is_available() or self._is_on_cooldown(name):
                continue
            if needs_tools and not provider.supports_tools:
                continue
            quota = provider.get_quota_percent()
            if quota < 1.0:
                model = provider.get_model_for_task(task_type, light=True, max_tier=max_tier)
                if not model:
                    continue
                logger.warning(f"Fallback to {name}/{model} (quota {quota:.0%})")
                return provider, model

        # Last resort: ignore cooldowns entirely
        for name in candidates:
            provider = self.providers.get(name)
            if not provider or not provider.is_available():
                continue
            if needs_tools and not provider.supports_tools:
                continue
            model = provider.get_model_for_task(task_type, light=True)
            if model:
                logger.warning(f"Last resort: {name}/{model} (ignoring cooldown)")
                return provider, model

        logger.error(f"No available provider for task type: {task_type.value}")
        return None

    async def complete(
        self,
        messages: list[Message],
        task_type: TaskType = TaskType.CHAT,
        tools: Optional[list] = None,
        prefer_light: bool = False,
    ) -> CompletionResult:
        """Route a completion request with automatic fallback on rate limits.

        Alternative method not used by Orchestrator (which handles routing externally).
        Tries providers in priority order. On 429 RateLimitError, sets a
        cooldown and moves to next provider.
        """
        needs_tools = bool(tools)
        table = self.ROUTING_TABLE_LIGHT if prefer_light else self.ROUTING_TABLE
        candidates = table.get(task_type, table[TaskType.CHAT])
        last_error: Optional[Exception] = None

        for name in candidates:
            provider = self.providers.get(name)
            if not provider or not provider.is_available() or self._is_on_cooldown(name):
                continue
            if needs_tools and not provider.supports_tools:
                continue

            quota = provider.get_quota_percent()
            use_light = prefer_light or quota >= QUOTA_LIGHT_THRESHOLD
            model = provider.get_model_for_task(task_type, light=use_light)

            try:
                tier = "light" if use_light else "heavy"
                logger.info(f"Trying {name}/{model} ({tier}) for {task_type.value}")
                result = await provider.complete(messages, model, tools=tools)
                return result
            except Exception as e:
                last_error = e
                error_str = str(e).lower()
                status = getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)
                is_rate_limit = (
                    status == 429
                    or "rate_limit" in error_str
                    or "429" in error_str
                    or type(e).__name__ in ("RateLimitError", "HTTPStatusError")
                )
                if is_rate_limit:
                    # TPM errors get short cooldown, RPD/RPM get long
                    is_tpm = "tokens" in error_str and ("per minute" in error_str or "tpm" in error_str)
                    cooldown = COOLDOWN_TPM if is_tpm else COOLDOWN_RATE_LIMIT
                    logger.warning(f"Rate limited by {name} ({'TPM' if is_tpm else 'RPM/RPD'}), cooldown {cooldown}s: {e}")
                    self.set_cooldown(name, cooldown)
                else:
                    logger.error(f"Provider {name} failed: {e}")
                    self.set_cooldown(name, COOLDOWN_ERROR)

        raise RuntimeError(
            f"All providers exhausted for {task_type.value}"
        ) from last_error
