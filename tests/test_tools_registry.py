"""Tests for ToolRegistry (tools/registry.py)."""

import pytest

from tools.registry import ToolRegistry, _CORE_TOOLS, _TOOL_ALIASES, _TOOL_GROUPS


@pytest.fixture
def registry():
    r = ToolRegistry()

    async def mock_tool(param: str = "") -> str:
        return f"result:{param}"

    async def mock_search(query: str = "") -> str:
        return f"found:{query}"

    r.register(
        "test_tool", "A test tool", {"type": "object", "properties": {}}, mock_tool
    )
    r.register(
        "web_search", "Search", {"type": "object", "properties": {}}, mock_search
    )
    return r


# --- Registration ---


def test_register_tool(registry):
    assert "test_tool" in registry.list_tools()


def test_register_multiple():
    r = ToolRegistry()

    async def noop() -> str:
        return ""

    r.register("a", "A", {}, noop)
    r.register("b", "B", {}, noop)
    assert len(r.list_tools()) == 2


# --- Execution ---


@pytest.mark.asyncio
async def test_execute_basic(registry):
    result = await registry.execute("test_tool", {"param": "hello"})
    assert result == "result:hello"


@pytest.mark.asyncio
async def test_execute_unknown():
    r = ToolRegistry()
    result = await r.execute("nonexistent", {})
    assert result.startswith("Error: Unknown tool")


@pytest.mark.asyncio
async def test_execute_alias(registry):
    result = await registry.execute("search", {"query": "test"})
    assert result == "found:test"


@pytest.mark.asyncio
async def test_execute_invalid_args(registry):
    # Non-dict args should be converted to empty dict
    result = await registry.execute("test_tool", "not_a_dict")
    assert result == "result:"


# --- Schema ---


def test_openai_schema(registry):
    schemas = registry.get_openai_schema()
    names = {s["function"]["name"] for s in schemas}
    assert "web_search" in names  # core tool


# --- Groups ---


def test_group_toggle(registry):
    assert registry.set_group_enabled("info", False) is True
    assert "info" not in registry._enabled_groups
    assert registry.set_group_enabled("info", True) is True
    assert "info" in registry._enabled_groups


def test_group_toggle_unknown(registry):
    assert registry.set_group_enabled("nonexistent_group", True) is False


def test_groups_info(registry):
    info = registry.get_groups_info()
    names = {g["name"] for g in info}
    assert "info" in names
    assert "files" in names


# --- Constants ---


def test_core_tools_not_empty():
    assert len(_CORE_TOOLS) > 0
    assert "web_search" in _CORE_TOOLS


def test_aliases_resolve():
    assert _TOOL_ALIASES["search"] == "web_search"
    assert _TOOL_ALIASES["shell"] == "execute_shell"


def test_groups_defined():
    assert "info" in _TOOL_GROUPS
    assert "files" in _TOOL_GROUPS
    assert "code" in _TOOL_GROUPS
