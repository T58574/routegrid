"""Tests for SmartRouter caching (core/smart_router.py)."""

import time

from core.smart_router import _cached_which, _which_cache


def test_cached_which_returns_bool():
    # python should always be available
    result = _cached_which("python")
    assert isinstance(result, bool)
    assert result is True


def test_cached_which_nonexistent():
    result = _cached_which("definitely_not_a_real_binary_xyz123")
    assert result is False


def test_cached_which_uses_cache():
    """Second call should use cache (same object reference in _which_cache)."""
    _which_cache.clear()
    _cached_which("python")
    assert "python" in _which_cache
    cached_result, cached_time = _which_cache["python"]
    # Call again — time should be the same (cached)
    _cached_which("python")
    _, second_time = _which_cache["python"]
    assert second_time == cached_time


def test_cached_which_ttl_expired():
    """Expired cache entry should be refreshed."""
    _which_cache.clear()
    _which_cache["python"] = (True, time.monotonic() - 120)  # expired 60s ago
    _cached_which("python")
    _, new_time = _which_cache["python"]
    assert time.monotonic() - new_time < 1  # freshly updated
