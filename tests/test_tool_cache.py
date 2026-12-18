"""Tests for tool result caching (tools/registry.py)."""

import asyncio

import pytest

from tools.registry import ToolRegistry, _CACHEABLE_TOOLS, _CACHE_INVALIDATING_TOOLS


@pytest.fixture
def registry():
    r = ToolRegistry()
    call_count = {"n": 0}

    async def mock_read_file(path: str = "") -> str:
        call_count["n"] += 1
        return f"content of {path}"

    async def mock_edit_file(path: str = "", content: str = "") -> str:
        return "OK"

    r.register(
        "read_file", "Read a file", {"type": "object", "properties": {}}, mock_read_file
    )
    r.register(
        "edit_file", "Edit a file", {"type": "object", "properties": {}}, mock_edit_file
    )
    return r, call_count


@pytest.mark.asyncio
async def test_cache_hit(registry):
    r, count = registry
    result1 = await r.execute("read_file", {"path": "test.py"})
    result2 = await r.execute("read_file", {"path": "test.py"})
    assert result1 == result2
    assert count["n"] == 1  # second call was cached


@pytest.mark.asyncio
async def test_cache_miss_different_args(registry):
    r, count = registry
    await r.execute("read_file", {"path": "a.py"})
    await r.execute("read_file", {"path": "b.py"})
    assert count["n"] == 2  # different args, no cache hit


@pytest.mark.asyncio
async def test_cache_invalidated_by_write(registry):
    r, count = registry
    await r.execute("read_file", {"path": "test.py"})
    assert count["n"] == 1
    await r.execute(
        "edit_file", {"path": "test.py", "content": "new"}
    )  # invalidates cache
    await r.execute("read_file", {"path": "test.py"})
    assert count["n"] == 2  # cache was cleared


def test_cacheable_tools_defined():
    assert "read_file" in _CACHEABLE_TOOLS
    assert "list_project" in _CACHEABLE_TOOLS


def test_invalidating_tools_defined():
    assert "edit_file" in _CACHE_INVALIDATING_TOOLS
    assert "create_file" in _CACHE_INVALIDATING_TOOLS
