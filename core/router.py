import logging
import time
from collections import deque
from typing import Optional
from providers.base import BaseProvider, TaskType

logger = logging.getLogger(__name__)

# Quota thresholds for switching to light models
QUOTA_LIGHT_THRESHOLD = 0.7  # >70% used → prefer light models
QUOTA_CRITICAL_THRESHOLD = 0.9  # >90% used → force light models, deprioritize provider

# Default cooldown durations
COOLDOWN_TPM = 3.0  # TPM 429 — short wait, resets every minute
COOLDOWN_RATE_LIMIT = 60.0  # RPM/RPD 429 — standard cooldown
COOLDOWN_ERROR = 30.0  # Other errors

# Health tracking
HEALTH_MIN = 0.3  # Providers below this are skipped
HEALTH_LATENCY_WINDOW = 10  # Number of recent response times to track

# Capability requirements per task/request attribute
_TASK_CAPABILITIES: dict[TaskType, str] = {
    TaskType.VISION: "vision",
    TaskType.CODING: "coding",
}


class ProviderRouter:
    """Routes requests to the best available provider based on task type, rate limits, and quota."""

    def __init__(
        self,
        routing_table: dict[TaskType, list[str]] | None = None,
        routing_table_light: dict[TaskType, list[str]] | None = None,
    ):
        self.providers: dict[str, BaseProvider] = {}
        self.cooldowns: dict[str, float] = {}  # provider -> timestamp when available
        self._health: dict[str, float] = {}  # provider -> health score [0.0, 1.0]
        self._latency: dict[str, deque] = {}  # provider -> deque of response times
        self._consec_failures: dict[
            str, int
        ] = {}  # provider -> consecutive failure count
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

    def set_cooldown(
        self, provider_name: str, seconds: float = COOLDOWN_RATE_LIMIT
    ) -> None:
        """Set a rate-limit cooldown for a provider."""
        if provider_name not in self.providers:
            logger.warning(f"set_cooldown called for unknown provider: {provider_name}")
        self.cooldowns[provider_name] = time.time() + seconds
        logger.warning(f"Provider {provider_name} on cooldown for {seconds}s")

    def _is_on_cooldown(self, provider_name: str) -> bool:
        deadline = self.cooldowns.get(provider_name, 0)
        return time.time() < deadline

    def _health_score(self, provider_name: str) -> float:
        return self._health.get(provider_name, 1.0)

    def report_success(self, provider_name: str) -> None:
        """Record a successful completion — improves health, resets failure streak."""
        self._health[provider_name] = min(
            1.0, self._health.get(provider_name, 1.0) + 0.1
        )
        self._consec_failures[provider_name] = 0

    def report_failure(self, provider_name: str) -> None:
        """Record a failed completion — degrades health, extends cooldown exponentially."""
        self._health[provider_name] = max(
            0.0, self._health.get(provider_name, 1.0) - 0.3
        )
        failures = self._consec_failures.get(provider_name, 0) + 1
        self._consec_failures[provider_name] = failures
        backoff = COOLDOWN_ERROR * (2 ** min(failures - 1, 4))
        self.set_cooldown(provider_name, backoff)
        logger.warning(
            f"Provider {provider_name} failure #{failures}, health={self._health[provider_name]:.1f}, backoff={backoff}s"
        )

    def report_rate_limit(self, provider_name: str, is_tpm: bool = False) -> None:
        """Record a rate limit hit with exponential backoff."""
        failures = self._consec_failures.get(provider_name, 0) + 1
        self._consec_failures[provider_name] = failures
        base = COOLDOWN_TPM if is_tpm else COOLDOWN_RATE_LIMIT
        backoff = base * (2 ** min(failures - 1, 3))  # max 8x multiplier
        self.set_cooldown(provider_name, backoff)
        self._health[provider_name] = max(
            0.0, self._health.get(provider_name, 1.0) - 0.15
        )
        logger.warning(
            f"Rate limited by {provider_name} ({'TPM' if is_tpm else 'RPM/RPD'}), "
            f"failure #{failures}, backoff={backoff}s"
        )

    def report_latency(self, provider_name: str, seconds: float) -> None:
        """Record a response latency sample (sliding window of last 10)."""
        if provider_name not in self._latency:
            self._latency[provider_name] = deque(maxlen=HEALTH_LATENCY_WINDOW)
        self._latency[provider_name].append(seconds)

    def get_avg_latency(self, provider_name: str) -> float:
        """Return average latency for a provider; 0.0 if no data."""
        samples = self._latency.get(provider_name)
        if not samples:
            return 0.0
        return sum(samples) / len(samples)

    def select_provider(
        self,
        task_type: TaskType,
        prefer_light: bool = False,
        estimated_tokens: int = 0,
        needs_tools: bool = False,
        max_tier: int = 3,
    ) -> Optional[tuple[BaseProvider, str]]:
        """Select best provider + model for the given task type.

        Uses progressive tier escalation: tries tier 1 (smartest) models first
        across all providers, then tier 2, then tier 3. This ensures the most
        capable model is always used when available.

        prefer_light=True uses ROUTING_TABLE_LIGHT (Gemini/Cerebras first).
        estimated_tokens: rough token estimate for TPM budget check.
        needs_tools=True skips providers where supports_tools is False, and
        requires selected model to have "tools" capability.

        Returns (provider, model) or None if no provider is available.
        """
        table = self.ROUTING_TABLE_LIGHT if prefer_light else self.ROUTING_TABLE
        candidates = table.get(task_type, table[TaskType.CHAT])

        # Build required capabilities list
        required_caps: list[str] = []
        if needs_tools:
            required_caps.append("tools")
        task_cap = _TASK_CAPABILITIES.get(task_type)
        if task_cap:
            required_caps.append(task_cap)

        # Progressive tier escalation: try smartest models first (tier 1 → 2 → 3)
        # For non-light tasks, start at tier 1 and escalate. For light tasks, use any tier.
        tier_limit = 1 if not prefer_light else max_tier
        while tier_limit <= max_tier:
            eligible: list[tuple[int, float, str, BaseProvider, str]] = []
            for idx, name in enumerate(candidates):
                provider = self.providers.get(name)
                if (
                    not provider
                    or not provider.is_available()
                    or self._is_on_cooldown(name)
                ):
                    continue
                if needs_tools and not provider.supports_tools:
                    logger.debug(f"Skipping {name} (no tool support)")
                    continue
                if self._health_score(name) < HEALTH_MIN:
                    logger.info(
                        f"Skipping {name} (health {self._health_score(name):.1f})"
                    )
                    continue

                quota = provider.get_quota_percent()

                # Skip providers with critical quota — try next provider first
                if quota >= QUOTA_CRITICAL_THRESHOLD:
                    logger.info(
                        f"Skipping {name} (quota {quota:.0%}), trying next provider"
                    )
                    continue

                # Check TPM budget if estimate provided
                if estimated_tokens > 0 and not provider.has_tpm_budget(
                    estimated_tokens
                ):
                    logger.info(
                        f"Skipping {name} (TPM budget insufficient for ~{estimated_tokens} tokens)"
                    )
                    continue

                # During tier escalation (tier_limit < max_tier), force heavy chain
                # to maximize intelligence. Only apply quota-based light at final tier.
                if tier_limit < max_tier:
                    use_light = False
                else:
                    use_light = prefer_light or quota >= QUOTA_LIGHT_THRESHOLD

                model = provider.get_model_for_task(
                    task_type,
                    light=use_light,
                    max_tier=tier_limit,
                    required_capabilities=required_caps,
                )
                if not model:
                    continue
                eligible.append(
                    (idx, self.get_avg_latency(name), name, provider, model)
                )

            if eligible:
                eligible.sort(key=lambda x: (x[0], x[1]))
                _, _, name, provider, model = eligible[0]
                tier_label = f"tier{tier_limit}"
                logger.debug(
                    f"Selected {name}/{model} ({tier_label}, latency {self.get_avg_latency(name):.2f}s) for {task_type.value}"
                )
                return provider, model

            if tier_limit < max_tier:
                logger.debug(
                    f"No tier {tier_limit} models available for {task_type.value}, trying tier {tier_limit + 1}"
                )
            tier_limit += 1

        # Fallback: try any provider with remaining quota (even critical), ignore TPM
        for name in candidates:
            provider = self.providers.get(name)
            if (
                not provider
                or not provider.is_available()
                or self._is_on_cooldown(name)
            ):
                continue
            if needs_tools and not provider.supports_tools:
                continue
            quota = provider.get_quota_percent()
            if quota < 1.0:
                model = provider.get_model_for_task(
                    task_type,
                    light=True,
                    max_tier=max_tier,
                    required_capabilities=required_caps,
                )
                if not model:
                    continue
                logger.warning(f"Fallback to {name}/{model} (quota {quota:.0%})")
                return provider, model

        # Last resort: ignore cooldowns, try ALL registered providers (not just routing table).
        # Still check TPM budget to avoid sending to fully exhausted providers.
        tools_caps = ["tools"] if needs_tools else []
        all_providers = list(
            dict.fromkeys(list(candidates) + list(self.providers.keys()))
        )
        for name in all_providers:
            provider = self.providers.get(name)
            if not provider or not provider.is_available():
                continue
            if needs_tools and not provider.supports_tools:
                continue
            if estimated_tokens > 0 and not provider.has_tpm_budget(
                estimated_tokens
            ):
                logger.info(
                    f"Last resort: skipping {name} (TPM budget insufficient "
                    f"for ~{estimated_tokens} tokens)"
                )
                continue
            model = provider.get_model_for_task(
                task_type, light=True, required_capabilities=tools_caps
            )
            if model:
                logger.warning(
                    f"Last resort: {name}/{model} (ignoring cooldown, expanded search)"
                )
                return provider, model
        # Absolute last resort: drop tool caps, try ALL providers
        if needs_tools:
            for name in all_providers:
                provider = self.providers.get(name)
                if not provider or not provider.is_available():
                    continue
                model = provider.get_model_for_task(task_type, light=True)
                if model:
                    logger.warning(
                        f"Absolute last resort: {name}/{model} (no tool cap, expanded)"
                    )
                    return provider, model

        logger.error(
            f"No available provider for task type: {task_type.value} (tried {len(all_providers)} providers)"
        )
        return None
