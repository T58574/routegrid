import asyncio
from types import SimpleNamespace

import pytest

from core.completion_engine import CompletionEngine
from core.hooks import HookEvent
from core.token_tracker import TokenTracker
from memory.sessions import SessionManager
from providers.base import CompletionResult, Message, TaskType


class DummyProvider:
    name = "dummy"
    supports_tools = True

    async def complete(self, messages, model, tools=None, stream=False):
        return CompletionResult(
            content="Short title",
            provider=self.name,
            model=model,
            input_tokens=11,
            output_tokens=7,
        )

    def is_available(self):
        return True

    def get_model_context_window(self, model):
        return 8192


class DummyRouter:
    def __init__(self, provider):
        self.provider = provider
        self.successes = []
        self.latencies = []

    def select_provider(
        self,
        task_type,
        prefer_light=False,
        estimated_tokens=0,
        needs_tools=False,
        max_tier=3,
    ):
        return self.provider, "dummy-model"

    def report_success(self, provider_name):
        self.successes.append(provider_name)

    def report_latency(self, provider_name, seconds):
        self.latencies.append((provider_name, seconds))

    def report_rate_limit(self, provider_name, is_tpm=False):
        pass

    def report_failure(self, provider_name):
        pass

    def set_cooldown(self, provider_name, seconds=0):
        pass


class DummyHooks:
    def __init__(self):
        self.events = []

    async def fire(self, event, context):
        self.events.append((event, context))
        return []


@pytest.mark.asyncio
async def test_completion_engine_complete_uses_call_scoped_metadata(monkeypatch):
    provider = DummyProvider()
    router = DummyRouter(provider)
    hooks = DummyHooks()
    engine = CompletionEngine(
        router=router,
        context=SimpleNamespace(),
        tools=SimpleNamespace(),
        token_tracker=TokenTracker(),
        hooks=hooks,
    )

    bg_tasks = []
    usage_calls = []
    activity_calls = []

    def _safe_bg(coro, name=""):
        task = asyncio.create_task(coro)
        bg_tasks.append(task)
        return task

    async def _record_usage(**kwargs):
        usage_calls.append(kwargs)

    async def _log_activity(type, title, metadata=None, tokens_used=0, cost_usd=0.0):
        activity_calls.append(
            {
                "type": type,
                "title": title,
                "metadata": metadata or {},
                "tokens_used": tokens_used,
                "cost_usd": cost_usd,
            }
        )

    monkeypatch.setattr("core.completion_engine.safe_bg", _safe_bg)
    monkeypatch.setattr("memory.budget.record_usage", _record_usage)
    monkeypatch.setattr("core.completion_engine.log_activity", _log_activity)

    result, used_provider, used_model = await engine.complete(
        [Message(role="user", content="name this chat")],
        TaskType.CHAT,
        session_id="sess-title",
        run_id="run-title",
        request_id="req-title",
        purpose="session_title",
        prefer_light=True,
    )
    await asyncio.gather(*bg_tasks)

    assert result is not None
    assert used_provider is provider
    assert used_model == "dummy-model"
    assert router.successes == ["dummy"]
    assert usage_calls[0]["session_id"] == "sess-title"

    pre_ctx = next(ctx for event, ctx in hooks.events if event == HookEvent.PRE_LLM_CALL)
    post_ctx = next(
        ctx for event, ctx in hooks.events if event == HookEvent.POST_LLM_CALL
    )
    assert pre_ctx["session_id"] == "sess-title"
    assert pre_ctx["run_id"] == "run-title"
    assert pre_ctx["request_id"] == "req-title"
    assert pre_ctx["purpose"] == "session_title"
    assert len(pre_ctx["prompt_hash"]) == 64
    assert post_ctx["status"] == "success"
    assert post_ctx["session_id"] == "sess-title"
    assert post_ctx["run_id"] == "run-title"
    assert post_ctx["request_id"] == "req-title"
    assert post_ctx["purpose"] == "session_title"
    assert len(post_ctx["prompt_hash"]) == 64
    assert len(post_ctx["response_hash"]) == 64

    llm_log = next(call for call in activity_calls if call["type"] == "llm_call")
    assert llm_log["title"] == "session_title"
    assert llm_log["metadata"]["status"] == "success"
    assert llm_log["metadata"]["session_id"] == "sess-title"
    assert llm_log["metadata"]["run_id"] == "run-title"
    assert llm_log["metadata"]["request_id"] == "req-title"


@pytest.mark.asyncio
async def test_completion_engine_fires_post_llm_hook_for_errors(monkeypatch):
    class FailingProvider(DummyProvider):
        async def complete(self, messages, model, tools=None, stream=False):
            raise RuntimeError("boom")

    provider = FailingProvider()
    router = DummyRouter(provider)
    hooks = DummyHooks()
    engine = CompletionEngine(
        router=router,
        context=SimpleNamespace(),
        tools=SimpleNamespace(),
        token_tracker=TokenTracker(),
        hooks=hooks,
    )

    bg_tasks = []

    def _safe_bg(coro, name=""):
        task = asyncio.create_task(coro)
        bg_tasks.append(task)
        return task

    monkeypatch.setattr("core.completion_engine.safe_bg", _safe_bg)

    result, used_provider, used_model = await engine.complete(
        [Message(role="user", content="fail")],
        TaskType.CHAT,
        session_id="sess-error",
        run_id="run-error",
        request_id="req-error",
        purpose="test_error",
        prefer_light=True,
    )
    await asyncio.gather(*bg_tasks)

    assert result is None
    assert used_provider is None
    assert used_model is None

    post_ctx = [
        ctx for event, ctx in hooks.events if event == HookEvent.POST_LLM_CALL
    ]
    assert post_ctx
    assert post_ctx[0]["status"] == "error"
    assert post_ctx[0]["run_id"] == "run-error"
    assert post_ctx[0]["request_id"] == "req-error"
    assert post_ctx[0]["error"] == "RuntimeError: boom"
    assert len(post_ctx[0]["prompt_hash"]) == 64
    assert post_ctx[0]["response_hash"] == ""


@pytest.mark.asyncio
async def test_session_manager_generate_session_name_uses_gateway():
    captured = {}

    class DummyGateway:
        async def complete(self, messages, task_type, **kwargs):
            captured["messages"] = messages
            captured["task_type"] = task_type
            captured.update(kwargs)
            return CompletionResult(content="Короткое имя"), None, None

    manager = SessionManager()
    name = await manager.generate_session_name(
        "Придумай заголовок",
        DummyGateway(),
        session_id="session-123",
        request_id="request-456",
    )

    assert name == "Короткое имя"
    assert captured["task_type"] == TaskType.CHAT
    assert captured["prefer_light"] is True
    assert captured["session_id"] == "session-123"
    assert captured["request_id"] == "request-456"
    assert captured["purpose"] == "session_title"
    assert len(captured["messages"]) == 1
