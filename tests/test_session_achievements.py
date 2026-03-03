from __future__ import annotations

import aiosqlite

from gamification.session_achievements import SessionAchievementsService
from memory.migrations import migrate_4_session_achievement_showcase


class _NoCloseConnection:
    __slots__ = ("_real",)

    def __init__(self, real: aiosqlite.Connection):
        object.__setattr__(self, "_real", real)

    async def close(self):
        pass

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_real"), name)


async def _create_session_db() -> _NoCloseConnection:
    raw = await aiosqlite.connect(":memory:")
    await raw.execute("PRAGMA foreign_keys=ON")
    await raw.executescript("""
        CREATE TABLE IF NOT EXISTS sessions (
            id TEXT PRIMARY KEY,
            name TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_active TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            message_count INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS session_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            metadata TEXT DEFAULT '{}',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
        );
    """)
    await migrate_4_session_achievement_showcase(raw)
    await migrate_4_session_achievement_showcase(raw)
    await raw.commit()
    return _NoCloseConnection(raw)


class TestSessionAchievementsMigration:
    async def test_migration_v4_idempotent_and_tables_exist(self):
        db = await _create_session_db()
        try:
            cursor = await db.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name IN ('session_achievement_events', 'session_achievement_showcase')"
            )
            names = {row[0] for row in await cursor.fetchall()}
            assert "session_achievement_events" in names
            assert "session_achievement_showcase" in names
        finally:
            await object.__getattribute__(db, "_real").close()


class TestSessionAchievementsRules:
    async def test_recalculate_session_is_deterministic_and_no_duplicates(self):
        db = await _create_session_db()

        async def _db_factory():
            return db

        try:
            await db.execute(
                "INSERT INTO sessions (id, name, created_at, last_active, message_count) "
                "VALUES (?, ?, ?, ?, ?)",
                ("s1", "Alpha", "2026-02-01 09:00:00", "2026-02-03 01:30:00", 21),
            )
            await db.execute(
                "INSERT INTO sessions (id, name, created_at, last_active, message_count) "
                "VALUES (?, ?, ?, ?, ?)",
                ("s2", "Beta", "2026-02-10 09:00:00", "2026-02-10 10:00:00", 1),
            )

            rows = [
                ("s1", "user", "python async service api metrics", "2026-02-01 09:00:00"),
                ("s1", "assistant", "ack", "2026-02-01 09:02:00"),
                ("s1", "user", "batch recompute migration schema tests", "2026-02-01 09:05:00"),
                ("s1", "assistant", "ack", "2026-02-01 09:07:00"),
                ("s1", "user", "dashboard history counters topics", "2026-02-02 10:00:00"),
                ("s1", "assistant", "ack", "2026-02-02 10:05:00"),
                ("s1", "user", "night update after midnight", "2026-02-03 01:10:00"),
                ("s1", "assistant", "ack", "2026-02-03 01:12:00"),
            ]
            for row in rows:
                await db.execute(
                    "INSERT INTO session_messages (session_id, role, content, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    row,
                )
            # Add extra messages to pass 20+ threshold.
            for idx in range(13):
                await db.execute(
                    "INSERT INTO session_messages (session_id, role, content, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (
                        "s1",
                        "user" if idx % 2 == 0 else "assistant",
                        f"extra message {idx}",
                        "2026-02-03 02:00:00",
                    ),
                )
            await db.commit()

            service = SessionAchievementsService(_db_factory)
            first = await service.recalculate_session("s1")
            second = await service.recalculate_session("s1")

            assert first["summary"]["unlocked_count"] >= 5
            assert second["summary"]["unlocked_count"] == first["summary"]["unlocked_count"]
            assert second["new_achievements"] == []

            first_ids = sorted([a["id"] for a in first["achievements"] if a["unlocked"]])
            second_ids = sorted([a["id"] for a in second["achievements"] if a["unlocked"]])
            assert first_ids == second_ids
        finally:
            await object.__getattribute__(db, "_real").close()

    async def test_batch_recompute_handles_multiple_sessions(self):
        db = await _create_session_db()

        async def _db_factory():
            return db

        try:
            await db.execute(
                "INSERT INTO sessions (id, created_at, last_active, message_count) "
                "VALUES ('s1', '2026-02-01 09:00:00', '2026-02-01 09:01:00', 2)"
            )
            await db.execute(
                "INSERT INTO sessions (id, created_at, last_active, message_count) "
                "VALUES ('s2', '2026-02-02 10:00:00', '2026-02-02 10:01:00', 2)"
            )
            await db.execute(
                "INSERT INTO session_messages (session_id, role, content, created_at) VALUES "
                "('s1', 'user', 'hello', '2026-02-01 09:00:00'),"
                "('s1', 'assistant', 'hi', '2026-02-01 09:01:00'),"
                "('s2', 'user', 'hello', '2026-02-02 10:00:00'),"
                "('s2', 'assistant', 'hi', '2026-02-02 10:01:00')"
            )
            await db.commit()

            service = SessionAchievementsService(_db_factory)
            result = await service.recalculate_all_sessions(batch_size=1)
            assert result["processed"] == 2
            assert result["failed"] == 0
            assert result["ok"] is True
        finally:
            await object.__getattribute__(db, "_real").close()
