from types import SimpleNamespace

import aiosqlite
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from gamification.session_achievements import SessionAchievementsService
from interfaces.api.content_memory import register_content_memory_routes
from memory.sessions import SessionManager


class _NoCloseConnection:
    __slots__ = ("_real",)

    def __init__(self, real: aiosqlite.Connection):
        object.__setattr__(self, "_real", real)

    async def close(self):
        return None

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_real"), name)


@pytest_asyncio.fixture
async def achievements_app():
    raw = await aiosqlite.connect(":memory:")
    await raw.execute("PRAGMA foreign_keys=ON")
    await raw.executescript(
        """
        CREATE TABLE sessions (
            id TEXT PRIMARY KEY,
            name TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_active TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            message_count INTEGER DEFAULT 0
        );
        CREATE TABLE session_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            metadata TEXT DEFAULT '{}',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
        );
        CREATE TABLE session_achievement_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            achievement_id TEXT NOT NULL,
            unlocked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            metrics_json TEXT DEFAULT '{}',
            FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE,
            UNIQUE(session_id, achievement_id)
        );
        CREATE TABLE session_achievement_showcase (
            achievement_id TEXT PRIMARY KEY,
            achievement_name TEXT NOT NULL,
            achievement_desc TEXT NOT NULL,
            icon TEXT DEFAULT '',
            unlock_count INTEGER DEFAULT 0,
            first_unlocked_at TIMESTAMP,
            last_unlocked_at TIMESTAMP,
            last_session_id TEXT DEFAULT '',
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        """
    )
    await raw.execute(
        "INSERT INTO sessions (id, name, created_at, last_active, message_count) "
        "VALUES ('s-api', 'API Session', '2026-03-02 10:00:00', '2026-03-02 10:20:00', 12)"
    )
    for i in range(12):
        role = "user" if i % 2 == 0 else "assistant"
        ts = f"2026-03-02 10:{i:02d}:00"
        content = "python testing analytics orchestration topic " + str(i)
        await raw.execute(
            "INSERT INTO session_messages (session_id, role, content, created_at) "
            "VALUES (?, ?, ?, ?)",
            ("s-api", role, content, ts),
        )
    await raw.commit()

    wrapped = _NoCloseConnection(raw)

    async def _factory():
        return wrapped

    service = SessionAchievementsService(_factory)
    session_manager = SessionManager(_factory, achievements_service=service)

    app = FastAPI()
    app.state.session_manager = session_manager
    app.state.session_achievements = service
    app.state.orchestrator = SimpleNamespace(
        context=SimpleNamespace(clear=lambda: None),
        set_session_id=lambda _: None,
    )
    app.state.memory = SimpleNamespace(search_memories=lambda _: [])
    app.state.content_manager = SimpleNamespace(get_feed_status=lambda: {})
    app.state.symbiont_engine = SimpleNamespace(monitors={})
    app.state.user_mode = "auto"

    async def _auth_dep():
        return None

    register_content_memory_routes(app, _auth_dep)
    yield app
    await raw.close()


@pytest_asyncio.fixture
async def achievements_client(achievements_app):
    transport = ASGITransport(app=achievements_app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


class TestSessionAchievementsAPI:
    async def test_summary_and_history_endpoints(self, achievements_client):
        summary_resp = await achievements_client.get("/api/sessions/achievements/summary")
        history_resp = await achievements_client.get("/api/sessions/achievements/history?limit=5")

        assert summary_resp.status_code == 200
        assert history_resp.status_code == 200
        assert "totals" in summary_resp.json()
        assert "history" in history_resp.json()

    async def test_session_endpoint_returns_200_404_400(self, achievements_client):
        ok_resp = await achievements_client.get("/api/sessions/s-api/achievements")
        missing_resp = await achievements_client.get("/api/sessions/missing/achievements")
        bad_resp = await achievements_client.get("/api/sessions/%20/achievements")

        assert ok_resp.status_code == 200
        assert "summary" in ok_resp.json()
        assert missing_resp.status_code == 404
        assert bad_resp.status_code == 400

    async def test_batch_recompute_endpoint(self, achievements_client):
        resp = await achievements_client.post(
            "/api/sessions/achievements/recompute?batch_size=10&limit=0",
            json={},
        )
        assert resp.status_code == 200
        payload = resp.json()
        assert payload.get("processed", 0) >= 1

