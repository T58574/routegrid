"""Tests for core/router.py — provider selection, health, cooldowns, TPM."""


import pytest

from providers.base import BaseProvider, TaskType, CompletionResult


# ── Mock Provider ──────────────────────────────────────────────────────

class MockProvider(BaseProvider):
    """Minimal mock provider for router tests."""

    def __init__(
        self,
        name: str,
        available: bool = True,
        quota: float = 0.0,
        tpm_ok: bool = True,
        has_tools: bool = True,
        models: dict | None = None,
    ):
        self.name = name
        self._available = available
        self._quota = quota
        self._tpm_ok = tpm_ok
        self.supports_tools = has_tools
        self.supports_streaming = False

        # Default model chains
        self.MODEL_CHAINS = models or {
            TaskType.CHAT: [f"{name}-chat-v1"],
            TaskType.CODING: [f"{name}-code-v1"],
            TaskType.REASONING: [f"{name}-reason-v1"],
            TaskType.VISION: [f"{name}-vision-v1"],
        }
        self.MODEL_CHAINS_LIGHT = {
            k: [m.replace("-v1", "-lite") for m in v]
            for k, v in self.MODEL_CHAINS.items()
        }

        # Tier and capability metadata
        self.model_tiers = {}
        self.model_metadata = {}
        for chain in list(self.MODEL_CHAINS.values()) + list(self.MODEL_CHAINS_LIGHT.values()):
            for m in chain:
                self.model_tiers[m] = 1
                self.model_metadata[m] = {
                    "capabilities": ["tools", "coding", "vision"],
                }

    def is_available(self) -> bool:
        return self._available

    def get_quota_percent(self) -> float:
        return self._quota

    def has_tpm_budget(self, estimated_tokens: int = 3000) -> bool:
        return self._tpm_ok

    async def complete(self, messages, model, tools=None, stream=False):
        return CompletionResult(content="mock", provider=self.name, model=model)


# ── Router Tests ───────────────────────────────────────────────────────

class TestProviderRouter:

    def _make_router(self, providers: list[MockProvider]):
        from core.router import ProviderRouter
        router = ProviderRouter()
        for p in providers:
            router.register(p)
        return router

    def test_register_provider(self):
        """register() should add provider to internal dict."""
        from core.router import ProviderRouter
        router = ProviderRouter()
        p = MockProvider("test_provider")
        router.register(p)
        assert "test_provider" in router.providers

    def test_select_follows_routing_order(self):
        """select_provider should pick the first available provider in the chain."""
        p1 = MockProvider("groq")
        p2 = MockProvider("cerebras")
        router = self._make_router([p1, p2])
        router.ROUTING_TABLE[TaskType.CHAT] = ["groq", "cerebras"]

        result = router.select_provider(TaskType.CHAT)
        assert result is not None
        provider, model = result
        assert provider.name == "groq"

    def test_skips_unavailable_provider(self):
        """Should skip providers where is_available() is False."""
        p1 = MockProvider("groq", available=False)
        p2 = MockProvider("cerebras")
        router = self._make_router([p1, p2])
        router.ROUTING_TABLE[TaskType.CHAT] = ["groq", "cerebras"]

        result = router.select_provider(TaskType.CHAT)
        assert result is not None
        provider, _ = result
        assert provider.name == "cerebras"

    def test_skips_cooldown_provider(self):
        """Should skip providers on cooldown."""
        p1 = MockProvider("groq")
        p2 = MockProvider("cerebras")
        router = self._make_router([p1, p2])
        router.ROUTING_TABLE[TaskType.CHAT] = ["groq", "cerebras"]

        router.set_cooldown("groq", seconds=60)

        result = router.select_provider(TaskType.CHAT)
        assert result is not None
        provider, _ = result
        assert provider.name == "cerebras"

    def test_skips_critical_quota_provider(self):
        """Should skip providers with quota >= 90%."""
        p1 = MockProvider("groq", quota=0.95)
        p2 = MockProvider("cerebras", quota=0.3)
        router = self._make_router([p1, p2])
        router.ROUTING_TABLE[TaskType.CHAT] = ["groq", "cerebras"]

        result = router.select_provider(TaskType.CHAT)
        assert result is not None
        provider, _ = result
        assert provider.name == "cerebras"

    def test_skips_no_tpm_budget(self):
        """Should skip providers without TPM budget when estimated_tokens > 0."""
        p1 = MockProvider("groq", tpm_ok=False)
        p2 = MockProvider("cerebras", tpm_ok=True)
        router = self._make_router([p1, p2])
        router.ROUTING_TABLE[TaskType.CHAT] = ["groq", "cerebras"]

        result = router.select_provider(TaskType.CHAT, estimated_tokens=5000)
        assert result is not None
        provider, _ = result
        assert provider.name == "cerebras"

    def test_skips_no_tools_provider(self):
        """Should skip providers without tool support when needs_tools=True."""
        p1 = MockProvider("groq", has_tools=False)
        p2 = MockProvider("cerebras", has_tools=True)
        router = self._make_router([p1, p2])
        router.ROUTING_TABLE[TaskType.CHAT] = ["groq", "cerebras"]

        result = router.select_provider(TaskType.CHAT, needs_tools=True)
        assert result is not None
        provider, _ = result
        assert provider.name == "cerebras"

    def test_returns_none_when_all_exhausted(self):
        """Should return None when no provider is available at all."""
        p1 = MockProvider("groq", available=False)
        p2 = MockProvider("cerebras", available=False)
        router = self._make_router([p1, p2])
        router.ROUTING_TABLE[TaskType.CHAT] = ["groq", "cerebras"]

        result = router.select_provider(TaskType.CHAT)
        assert result is None

    def test_last_resort_checks_tpm(self):
        """Fix #3: last-resort should check TPM budget before sending."""
        p1 = MockProvider("groq", tpm_ok=False)
        p2 = MockProvider("cerebras", tpm_ok=False)
        router = self._make_router([p1, p2])
        router.ROUTING_TABLE[TaskType.CHAT] = ["groq", "cerebras"]

        # Both on cooldown → forces last-resort path
        router.set_cooldown("groq", 60)
        router.set_cooldown("cerebras", 60)

        # Also set critical quota to force past normal + fallback into last-resort
        p1._quota = 1.0
        p2._quota = 1.0

        result = router.select_provider(TaskType.CHAT, estimated_tokens=5000)
        # Should be None because last-resort now checks TPM
        assert result is None


class TestHealthTracking:

    def test_report_success_improves_health(self):
        from core.router import ProviderRouter
        router = ProviderRouter()
        p = MockProvider("groq")
        router.register(p)

        router._health["groq"] = 0.5
        router.report_success("groq")
        assert router._health["groq"] == 0.6

    def test_report_success_resets_failures(self):
        from core.router import ProviderRouter
        router = ProviderRouter()
        p = MockProvider("groq")
        router.register(p)

        router._consec_failures["groq"] = 3
        router.report_success("groq")
        assert router._consec_failures["groq"] == 0

    def test_report_failure_degrades_health(self):
        from core.router import ProviderRouter
        router = ProviderRouter()
        p = MockProvider("groq")
        router.register(p)

        router._health["groq"] = 1.0
        router.report_failure("groq")
        assert router._health["groq"] == 0.7

    def test_report_failure_sets_cooldown(self):
        from core.router import ProviderRouter
        router = ProviderRouter()
        p = MockProvider("groq")
        router.register(p)

        router.report_failure("groq")
        assert router._is_on_cooldown("groq")

    def test_report_failure_exponential_backoff(self):
        from core.router import ProviderRouter
        router = ProviderRouter()
        p = MockProvider("groq")
        router.register(p)

        # First failure: base cooldown
        router.report_failure("groq")
        first_deadline = router.cooldowns["groq"]

        # Second failure: should have longer cooldown
        router.report_failure("groq")
        second_deadline = router.cooldowns["groq"]

        assert second_deadline > first_deadline

    def test_low_health_provider_skipped(self):
        """Providers with health below HEALTH_MIN should be skipped."""
        from core.router import ProviderRouter, HEALTH_MIN
        p1 = MockProvider("groq")
        p2 = MockProvider("cerebras")
        router = ProviderRouter()
        router.register(p1)
        router.register(p2)
        router.ROUTING_TABLE[TaskType.CHAT] = ["groq", "cerebras"]

        router._health["groq"] = HEALTH_MIN - 0.1  # Below minimum

        result = router.select_provider(TaskType.CHAT)
        assert result is not None
        provider, _ = result
        assert provider.name == "cerebras"


class TestRateLimit:

    def test_report_rate_limit_sets_cooldown(self):
        from core.router import ProviderRouter
        router = ProviderRouter()
        p = MockProvider("groq")
        router.register(p)

        router.report_rate_limit("groq", is_tpm=False)
        assert router._is_on_cooldown("groq")

    def test_tpm_rate_limit_shorter_cooldown(self):
        """TPM rate limits should have shorter cooldowns than RPM/RPD."""
        from core.router import ProviderRouter, COOLDOWN_TPM, COOLDOWN_RATE_LIMIT
        router = ProviderRouter()
        p = MockProvider("groq")
        router.register(p)

        assert COOLDOWN_TPM < COOLDOWN_RATE_LIMIT

    def test_rate_limit_degrades_health(self):
        from core.router import ProviderRouter
        router = ProviderRouter()
        p = MockProvider("groq")
        router.register(p)

        router._health["groq"] = 1.0
        router.report_rate_limit("groq")
        assert router._health["groq"] < 1.0


class TestLatencyTracking:

    def test_report_latency(self):
        from core.router import ProviderRouter
        router = ProviderRouter()
        p = MockProvider("groq")
        router.register(p)

        router.report_latency("groq", 0.5)
        router.report_latency("groq", 1.0)
        avg = router.get_avg_latency("groq")
        assert avg == pytest.approx(0.75)

    def test_avg_latency_no_data(self):
        from core.router import ProviderRouter
        router = ProviderRouter()
        assert router.get_avg_latency("unknown") == 0.0

    def test_latency_sliding_window(self):
        """Latency should use a sliding window (max 10 samples)."""
        from core.router import ProviderRouter, HEALTH_LATENCY_WINDOW
        router = ProviderRouter()
        p = MockProvider("groq")
        router.register(p)

        # Add more samples than window size
        for i in range(HEALTH_LATENCY_WINDOW + 5):
            router.report_latency("groq", float(i))

        samples = router._latency["groq"]
        assert len(samples) == HEALTH_LATENCY_WINDOW


class TestConfigUpdate:

    def test_update_config_clears_cooldowns(self):
        from core.router import ProviderRouter
        router = ProviderRouter()
        p = MockProvider("groq")
        router.register(p)

        router.set_cooldown("groq", 60)
        assert router._is_on_cooldown("groq")

        router.update_config(
            routing_table={TaskType.CHAT: ["groq"]},
            routing_table_light={TaskType.CHAT: ["groq"]},
        )
        assert not router._is_on_cooldown("groq")
