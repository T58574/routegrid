import aiosqlite
import pytest
from pathlib import Path
from uuid import uuid4

from interfaces.web_server import _build_session_message_metadata
from memory.sessions import SessionManager


class _DummyAchievementsService:
    async def recalculate_session(self, session_id: str) -> None:
        return None


def test_build_session_message_metadata_includes_required_fields():
    metadata = _build_session_message_metadata(
        mode="auto",
        backend="provider_api",
        provider="openai",
        model="gpt-5.4",
        total_tokens=42,
        input_tokens=30,
        output_tokens=12,
        tools=["read_file", "read_file", "execute_shell"],
        request_id="req-123",
        router_decision={
            "backend": "provider_api",
            "category": "analysis",
            "confidence": 0.93,
            "reasoning": "Needs explanation, not file edits",
            "used_llm": False,
            "fallback_chain": [],
        },
    )

    assert metadata == {
        "mode": "auto",
        "backend": "provider_api",
        "provider": "openai",
        "model": "gpt-5.4",
        "tokens": {"total": 42, "input": 30, "output": 12},
        "tools": ["read_file", "execute_shell"],
        "request_id": "req-123",
        "router_decision": {
            "backend": "provider_api",
            "category": "analysis",
            "confidence": 0.93,
            "reasoning": "Needs explanation, not file edits",
            "used_llm": False,
            "fallback_chain": [],
        },
    }


@pytest.mark.asyncio
async def test_session_manager_updates_message_metadata():
    db_path = Path("tests") / f"_session_metadata_{uuid4().hex}.sqlite"

    async def _db_factory():
        db = await aiosqlite.connect(db_path)
        await db.execute("PRAGMA foreign_keys=ON")
        return db

    try:
        db = await _db_factory()
        try:
            await db.executescript(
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
                """
            )
            await db.commit()
        finally:
            await db.close()

        manager = SessionManager(
            db_factory=_db_factory,
            achievements_service=_DummyAchievementsService(),
        )
        session_id = await manager.create_session()
        message_id = await manager.add_message(
            session_id,
            "user",
            "hello",
            metadata={"mode": "auto", "request_id": "req-1"},
        )

        await manager.update_message_metadata(
            message_id,
            {
                "backend": "provider_api",
                "provider": "openai",
                "model": "gpt-5.4",
                "tokens": {"total": 11, "input": 7, "output": 4},
                "tools": ["read_file"],
            },
        )

        messages = await manager.get_messages(session_id)
        assert len(messages) == 1
        assert messages[0]["id"] == message_id
        assert messages[0]["metadata"] == {
            "mode": "auto",
            "request_id": "req-1",
            "backend": "provider_api",
            "provider": "openai",
            "model": "gpt-5.4",
            "tokens": {"total": 11, "input": 7, "output": 4},
            "tools": ["read_file"],
        }
    finally:
        if db_path.exists():
            db_path.unlink()
