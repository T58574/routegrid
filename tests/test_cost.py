"""Tests for cost calculation (core/completion_engine.py)."""

from core.completion_engine import (
    calculate_cost,
    _load_price_cache,
    _module_price_cache,
)


def test_calculate_cost_zero_tokens():
    assert calculate_cost("unknown-model", "test", 0, 0) == 0.0


def test_calculate_cost_unknown_model():
    # Unknown model should return 0 cost (no pricing data)
    cost = calculate_cost("nonexistent-model-xyz", "test", 1000, 500)
    assert cost == 0.0


def test_calculate_cost_formula():
    """Verify the cost formula with known values."""
    import core.completion_engine as ce

    # Temporarily inject a known price
    original = ce._module_price_cache
    ce._module_price_cache = {"test-model": (1.0, 3.0)}  # $1/M input, $3/M output
    try:
        cost = calculate_cost("test-model", "provider", 1_000_000, 1_000_000)
        assert cost == 4.0  # $1 input + $3 output

        cost = calculate_cost("test-model", "provider", 500_000, 200_000)
        assert abs(cost - 1.1) < 0.001  # $0.5 input + $0.6 output
    finally:
        ce._module_price_cache = original


def test_price_cache_loads_once():
    """Price cache should be loaded once and reused."""
    cache1 = _load_price_cache()
    cache2 = _load_price_cache()
    assert cache1 is cache2  # Same object, not reloaded
