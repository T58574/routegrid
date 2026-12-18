"""Tests for ProviderRouter (core/router.py)."""

import time

import pytest

from providers.base import BaseProvider, TaskType
from core.router import ProviderRouter


class MockProvider(BaseProvider):
    """Minimal provider with MODEL_CHAINS for router testing."""

    def __init__(self, name: str):
        self.name = name
        self.supports_streaming = False
        self.supports_tools = True
        self._available = True
        model_id = f"{name}-model"
        self.MODEL_CHAINS = {t: [model_id] for t in TaskType}
        self.MODEL_CHAINS_LIGHT = self.MODEL_CHAINS
        self.model_tiers = {model_id: 1}
        self.model_metadata = {model_id: {"capabilities": ["chat", "coding", "tools"]}}
        self.limits = {}

    def is_available(self) -> bool:
        return self._available

    def get_quota_percent(self) -> float:
        return 0.0

    def has_tpm_budget(self, tokens: int) -> bool:
        return True

    def get_model_context_window(self, model: str) -> int:
        return 128000

    async def complete(self, messages, model, tools=None, stream=False):
        pass


def _make_router(*provider_names: str) -> ProviderRouter:
    """Create router with mock providers."""
    table = {t: list(provider_names) for t in TaskType}
    router = ProviderRouter(routing_table=table, routing_table_light=table)
    for name in provider_names:
        p = MockProvider(name)
        router.register(p)
    return router


# --- Registration ---


def test_register_provider():
    router = ProviderRouter()
    p = MockProvider("test")
    router.register(p)
    assert "test" in router.providers


# --- Selection ---


def test_select_provider_basic():
    router = _make_router("alpha", "beta")
    result = router.select_provider(TaskType.CHAT)
    assert result is not None
    provider, model = result
    assert provider.name == "alpha"


def test_select_provider_no_providers():
    router = ProviderRouter()
    result = router.select_provider(TaskType.CHAT)
    assert result is None


# --- Cooldowns ---


def test_cooldown_skips_provider():
    router = _make_router("alpha", "beta")
    router.set_cooldown("alpha", 60)
    result = router.select_provider(TaskType.CHAT)
    assert result is not None
    assert result[0].name == "beta"


def test_cooldown_expires():
    router = _make_router("alpha")
    router.cooldowns["alpha"] = time.time() - 1  # expired
    result = router.select_provider(TaskType.CHAT)
    assert result is not None
    assert result[0].name == "alpha"


# --- Health ---


def test_report_success_improves_health():
    router = _make_router("alpha")
    router._health["alpha"] = 0.5
    router.report_success("alpha")
    assert router._health["alpha"] == 0.6


def test_report_failure_degrades_health():
    router = _make_router("alpha")
    router._health["alpha"] = 1.0
    router.report_failure("alpha")
    assert router._health["alpha"] == 0.7
    assert router._consec_failures["alpha"] == 1


def test_health_below_threshold_skips():
    router = _make_router("alpha", "beta")
    router._health["alpha"] = 0.1  # below HEALTH_MIN (0.3)
    result = router.select_provider(TaskType.CHAT)
    assert result is not None
    assert result[0].name == "beta"


# --- Latency ---


def test_report_latency():
    router = _make_router("alpha")
    router.report_latency("alpha", 0.5)
    router.report_latency("alpha", 1.0)
    avg = router.get_avg_latency("alpha")
    assert avg == 0.75


def test_latency_no_data():
    router = _make_router("alpha")
    assert router.get_avg_latency("alpha") == 0.0


# --- Rate limiting ---


def test_rate_limit_sets_cooldown():
    router = _make_router("alpha")
    router.report_rate_limit("alpha", is_tpm=False)
    assert router._is_on_cooldown("alpha")


def test_model_rpm_budget_skips_exhausted_model():
    router = _make_router("alpha", "beta")
    alpha = router.providers["alpha"]
    alpha_model = alpha.MODEL_CHAINS[TaskType.CHAT][0]
    alpha.model_metadata[alpha_model]["requests_per_minute"] = 1
    alpha.record_model_usage(alpha_model)

    result = router.select_provider(TaskType.CHAT)
    assert result is not None
    assert result[0].name == "beta"


def test_provider_limits_apply_as_model_defaults():
    router = _make_router("alpha", "beta")
    alpha = router.providers["alpha"]
    alpha.limits = {"rpm": 1}
    alpha_model = alpha.MODEL_CHAINS[TaskType.CHAT][0]
    alpha.record_model_usage(alpha_model)

    result = router.select_provider(TaskType.CHAT)
    assert result is not None
    assert result[0].name == "beta"


# --- All providers unavailable ---


def test_all_on_cooldown_uses_last_resort():
    """When all providers on cooldown, router uses last_resort fallback."""
    router = _make_router("alpha", "beta")
    router.set_cooldown("alpha", 60)
    router.set_cooldown("beta", 60)
    result = router.select_provider(TaskType.CHAT)
    # Router has last_resort behavior — still returns something
    assert result is not None
