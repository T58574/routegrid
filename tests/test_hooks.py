"""Tests for the hook system (core/hooks.py + core/builtin_hooks.py)."""

import pytest

from core.builtin_hooks import LLMCallLogHook
from core.hooks import BaseHook, HookEvent, HookResult, HookManager


class DummyHook(BaseHook):
    name = "test_hook"
    event = HookEvent.PRE_TOOL_USE

    async def execute(self, context: dict) -> HookResult:
        return HookResult(ok=True, message="ok")


class BlockingHook(BaseHook):
    name = "blocking_hook"
    event = HookEvent.PRE_TOOL_USE

    async def execute(self, context: dict) -> HookResult:
        return HookResult(ok=True, block=True, message="blocked")


class FailingHook(BaseHook):
    name = "failing_hook"
    event = HookEvent.POST_TOOL_USE

    async def execute(self, context: dict) -> HookResult:
        raise ValueError("intentional test error")


# --- Registration ---


def test_register_hook():
    hm = HookManager()
    hook = DummyHook()
    hm.register(hook)
    assert len(hm._hooks[HookEvent.PRE_TOOL_USE]) == 1
    assert hm._hooks[HookEvent.PRE_TOOL_USE][0].name == "test_hook"


def test_register_multiple_events():
    hm = HookManager()
    h1 = DummyHook()
    h2 = FailingHook()
    hm.register(h1)
    hm.register(h2)
    assert len(hm._hooks[HookEvent.PRE_TOOL_USE]) == 1
    assert len(hm._hooks[HookEvent.POST_TOOL_USE]) == 1


# --- get_hooks_info ---


def test_get_hooks_info():
    hm = HookManager()
    hm.register(DummyHook())
    info = hm.get_hooks_info()
    assert len(info) == 1
    assert info[0]["name"] == "test_hook"
    assert info[0]["event"] == "pre_tool_use"
    assert info[0]["enabled"] is True


# --- set_enabled ---


def test_set_enabled():
    hm = HookManager()
    hm.register(DummyHook())
    assert hm.set_enabled("test_hook", False) is True
    assert hm._hooks[HookEvent.PRE_TOOL_USE][0].enabled is False
    assert hm.set_enabled("nonexistent", True) is False


# --- fire ---


@pytest.mark.asyncio
async def test_fire_hook():
    hm = HookManager()
    hm.register(DummyHook())
    results = await hm.fire(HookEvent.PRE_TOOL_USE, {"tool_name": "test"})
    assert len(results) == 1
    assert results[0].ok is True
    assert results[0].message == "ok"


@pytest.mark.asyncio
async def test_fire_skips_disabled():
    hm = HookManager()
    hook = DummyHook()
    hook.enabled = False
    hm.register(hook)
    results = await hm.fire(HookEvent.PRE_TOOL_USE, {})
    assert len(results) == 0


@pytest.mark.asyncio
async def test_fire_blocking_stops_chain():
    hm = HookManager()
    hm.register(BlockingHook())
    second = DummyHook()
    second.name = "after_block"
    hm.register(second)
    results = await hm.fire(HookEvent.PRE_TOOL_USE, {})
    assert len(results) == 1
    assert results[0].block is True


@pytest.mark.asyncio
async def test_fire_handles_exception():
    hm = HookManager()
    hm.register(FailingHook())
    results = await hm.fire(HookEvent.POST_TOOL_USE, {})
    assert len(results) == 1
    assert results[0].ok is False
    assert "intentional test error" in results[0].message


@pytest.mark.asyncio
async def test_fire_empty_event():
    hm = HookManager()
    results = await hm.fire(HookEvent.SESSION_START, {})
    assert results == []


@pytest.mark.asyncio
async def test_llm_call_log_hook_persists(monkeypatch):
    captured = {}

    async def _record_llm_call(**kwargs):
        captured.update(kwargs)

    monkeypatch.setattr("memory.llm_calls.record_llm_call", _record_llm_call)

    hook = LLMCallLogHook()
    result = await hook.execute(
        {
            "backend": "openai",
            "provider": "openai",
            "model": "gpt-test",
            "session_id": "sess-1",
            "run_id": "run-1",
            "request_id": "req-1",
            "purpose": "chat",
            "status": "success",
            "input_tokens": 10,
            "output_tokens": 5,
            "latency_ms": 123.4,
            "prompt_hash": "a" * 64,
            "response_hash": "b" * 64,
        }
    )

    assert result.ok is True
    assert captured["session_id"] == "sess-1"
    assert captured["run_id"] == "run-1"
    assert captured["request_id"] == "req-1"
    assert captured["backend"] == "openai"
    assert captured["provider"] == "openai"
    assert captured["model"] == "gpt-test"
    assert captured["prompt_hash"] == "a" * 64
    assert captured["response_hash"] == "b" * 64
