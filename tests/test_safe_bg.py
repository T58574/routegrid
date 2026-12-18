"""Tests for utils/async_utils.py (safe_bg, cancel_all_bg_tasks)."""

import asyncio

import pytest

from utils.async_utils import safe_bg, cancel_all_bg_tasks, _bg_tasks


@pytest.fixture(autouse=True)
def clean_bg_tasks():
    """Ensure clean state between tests."""
    _bg_tasks.clear()
    yield
    _bg_tasks.clear()


@pytest.mark.asyncio
async def test_safe_bg_success():
    result = []

    async def task():
        result.append(1)

    t = safe_bg(task(), "test_success")
    await t
    assert result == [1]


@pytest.mark.asyncio
async def test_safe_bg_tracks_task():
    async def slow():
        await asyncio.sleep(10)

    t = safe_bg(slow(), "test_tracking")
    assert t in _bg_tasks
    t.cancel()
    try:
        await t
    except asyncio.CancelledError:
        pass
    # After cancellation + done callback, task should be removed
    await asyncio.sleep(0.01)
    assert t not in _bg_tasks


@pytest.mark.asyncio
async def test_safe_bg_exception_logged(caplog):
    async def fail():
        raise ValueError("test error")

    t = safe_bg(fail(), "test_fail")
    await t
    assert "Background task 'test_fail' failed" in caplog.text


@pytest.mark.asyncio
async def test_cancel_all():
    tasks = []
    for i in range(3):

        async def slow(n=i):
            await asyncio.sleep(100)

        tasks.append(safe_bg(slow(), f"task_{i}"))
    assert len(_bg_tasks) == 3
    await cancel_all_bg_tasks()
    assert len(_bg_tasks) == 0
