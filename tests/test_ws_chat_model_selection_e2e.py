import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi.testclient import TestClient

from core.smart_router import Backend, RouterDecision, TaskCategory
import interfaces.web_server as web_server


class _DummyMemory:
    async def search_memories(self, _q: str):
        return []


class _DummyProvider:
    def __init__(self, models: list[str]):
        self.MODEL_CHAINS = {"chat": list(models)}
        self.MODEL_CHAINS_LIGHT = {"chat": []}

    def is_available(self) -> bool:
        return True


class _DummyRouter:
    def __init__(self):
        self.providers = {
            "openai": _DummyProvider(
                ["gpt-auto", "gpt-manual", "gpt-conflict", "gpt-from-payload"]
            )
        }


class _DummyOrchestrator:
    def __init__(self):
        self.router = _DummyRouter()
        self.llm_gateway = None
        self.context = SimpleNamespace(
            _working_project_root="",
            _working_project_md="",
            clear=lambda: None,
        )
        self._session_id = ""
        self._last_context_window = 0
        self._last_input_tokens = 0
        self.calls: list[dict] = []
        self._stats = {
            "last_provider": "openai",
            "last_model": "gpt-auto",
            "total_tokens": 0,
            "input_tokens": 0,
            "output_tokens": 0,
        }

    async def load_session(self, session_id: str, _history: list):
        self._session_id = session_id

    async def process_message_stream(
        self,
        _content: str,
        *,
        cancel_check,
        force_light=None,
        forced_provider: str = "",
        forced_model: str = "",
    ):
        _ = cancel_check
        self.calls.append(
            {
                "force_light": force_light,
                "forced_provider": forced_provider,
                "forced_model": forced_model,
            }
        )
        provider = forced_provider or "openai"
        model = forced_model or "gpt-auto"
        self._stats = {
            "last_provider": provider,
            "last_model": model,
            "total_tokens": 9,
            "input_tokens": 4,
            "output_tokens": 5,
        }
        yield f"reply::{provider}/{model}"

    def get_session_stats(self):
        return dict(self._stats)


def _collect_ws_events(client: TestClient, payload: dict, *, max_events: int = 10) -> list[dict]:
    events: list[dict] = []
    with client.websocket_connect("/ws/chat") as ws:
        ws.send_text(json.dumps(payload))
        for _ in range(max_events):
            event = json.loads(ws.receive_text())
            events.append(event)
            if event.get("type") == "done":
                break
    return events


def _build_client(monkeypatch):
    storage = {"__chat_model_selection": {"provider": "", "model": ""}}

    async def _fake_load(monitor_type: str, defaults: dict):
        raw = storage.get(monitor_type)
        data = dict(defaults)
        if isinstance(raw, dict):
            data.update(raw)
        return data

    async def _fake_save(monitor_type: str, payload: dict):
        storage[monitor_type] = dict(payload)

    monkeypatch.setattr(web_server, "_load_monitor_json_config", _fake_load)
    monkeypatch.setattr(web_server, "_save_monitor_json_config", _fake_save)

    orchestrator = _DummyOrchestrator()
    app = web_server.create_web_app(orchestrator, _DummyMemory(), session_manager=None)
    app.state.user_mode = "auto"
    app.state._mode_loaded = True
    client = TestClient(app)
    return client, app, orchestrator


def test_ws_chat_auto_model_selection_via_api(monkeypatch):
    client, app, orchestrator = _build_client(monkeypatch)
    try:
        app.state.smart_router.route = AsyncMock(
            return_value=RouterDecision(
                backend=Backend.PROVIDER_API,
                category=TaskCategory.QUESTION,
                confidence=0.88,
                reasoning="Question detected",
                used_llm=False,
                fallback_chain=[],
            )
        )

        resp = client.put("/api/chat/model-selection", json={"provider": "", "model": ""})
        assert resp.status_code == 200
        assert resp.json()["manual"] is False

        events = _collect_ws_events(
            client,
            {
                "type": "message",
                "content": "hello",
                "model_selection": {"provider": "openai", "model": "gpt-from-payload"},
            },
        )
        router_event = next(e for e in events if e.get("type") == "router_decision")
        done_event = next(e for e in events if e.get("type") == "done")

        assert router_event["backend"] == Backend.PROVIDER_API.value
        assert router_event["category"] == TaskCategory.QUESTION.value
        assert done_event["selected_provider"] == ""
        assert done_event["selected_model"] == ""
        assert orchestrator.calls[-1]["forced_provider"] == ""
        assert orchestrator.calls[-1]["forced_model"] == ""
        assert app.state.smart_router.route.await_count == 1
    finally:
        client.close()


def test_ws_chat_manual_model_selection_via_api(monkeypatch):
    client, app, orchestrator = _build_client(monkeypatch)
    try:
        app.state.smart_router.route = AsyncMock()

        resp = client.put(
            "/api/chat/model-selection",
            json={"provider": "openai", "model": "gpt-manual"},
        )
        assert resp.status_code == 200
        assert resp.json()["manual"] is True

        events = _collect_ws_events(
            client,
            {
                "type": "message",
                "content": "fix it",
                "model_selection": {"provider": "openai", "model": "gpt-conflict"},
            },
        )
        router_event = next(e for e in events if e.get("type") == "router_decision")
        done_event = next(e for e in events if e.get("type") == "done")

        assert router_event["backend"] == Backend.PROVIDER_API.value
        assert router_event["category"] == "model_manual"
        assert done_event["selected_provider"] == "openai"
        assert done_event["selected_model"] == "gpt-manual"
        assert orchestrator.calls[-1]["forced_provider"] == "openai"
        assert orchestrator.calls[-1]["forced_model"] == "gpt-manual"
        assert app.state.smart_router.route.await_count == 0
    finally:
        client.close()
