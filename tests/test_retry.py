"""Tests for provider retry logic (providers/base.py)."""

import pytest

from providers.base import _is_transient, retry_transient


def test_transient_connection_error():
    assert _is_transient(ConnectionError("Connection refused")) is True


def test_transient_timeout():
    assert _is_transient(TimeoutError("Request timeout")) is True


def test_transient_502():
    assert _is_transient(Exception("HTTP 502 Bad Gateway")) is True


def test_transient_503():
    assert _is_transient(Exception("503 Service Temporarily Unavailable")) is True


def test_not_transient_auth():
    assert _is_transient(Exception("401 Unauthorized")) is False


def test_not_transient_rate_limit():
    assert _is_transient(Exception("429 rate_limit_exceeded")) is False


@pytest.mark.asyncio
async def test_retry_success_on_second_attempt():
    calls = {"n": 0}

    async def flaky():
        calls["n"] += 1
        if calls["n"] == 1:
            raise ConnectionError("connection reset")
        return "ok"

    result = await retry_transient(flaky, max_retries=1, base_delay=0.01)
    assert result == "ok"
    assert calls["n"] == 2


@pytest.mark.asyncio
async def test_retry_no_retry_on_non_transient():
    calls = {"n": 0}

    async def auth_fail():
        calls["n"] += 1
        raise Exception("401 Unauthorized")

    with pytest.raises(Exception, match="401"):
        await retry_transient(auth_fail, max_retries=2, base_delay=0.01)
    assert calls["n"] == 1  # no retry on non-transient


@pytest.mark.asyncio
async def test_retry_exhausted():
    calls = {"n": 0}

    async def always_fail():
        calls["n"] += 1
        raise ConnectionError("connection timeout")

    with pytest.raises(ConnectionError):
        await retry_transient(always_fail, max_retries=1, base_delay=0.01)
    assert calls["n"] == 2  # original + 1 retry
