import aiosqlite

from gamification.session_achievements import SessionAchievementsService


class _NoCloseConnection:
    __slots__ = ("_real",)

    def __init__(self, real: aiosqlite.Connection):
        object.__setattr__(self, "_real", real)

    async def close(self):
        # Mirror pooled connection behavior in production
        return None

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_real"), name)


async def _create_db() -> _NoCloseConnection:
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
    await raw.commit()
    return _NoCloseConnection(raw)


async def _seed(db: _NoCloseConnection) -> None:
    await db.executescript(
        """
        INSERT INTO sessions (id, name, created_at, last_active, message_count) VALUES
        ('s1', 'First', '2026-03-01 10:00:00', '2026-03-01 10:40:00', 2),
        ('s2', 'Middle', '2026-03-02 12:00:00', '2026-03-02 12:20:00', 2),
        ('s3', 'Deep', '2026-03-03 11:00:00', '2026-03-03 11:45:00', 22);

        INSERT INTO session_messages (session_id, role, content, created_at) VALUES
        ('s1', 'user', 'start planning', '2026-03-01 10:01:00'),
        ('s1', 'assistant', 'ok', '2026-03-01 10:02:00'),
        ('s2', 'user', 'continue architecture', '2026-03-02 12:01:00'),
        ('s2', 'assistant', 'ack', '2026-03-02 12:02:00');
        """
    )

    # 22 messages, includes night activity and 6+ topic terms in user messages.
    for idx in range(22):
        role = "user" if idx % 2 == 0 else "assistant"
        ts = f"2026-03-03 0{idx // 6}:{10 + idx:02d}:00"
        if idx >= 12:
            ts = f"2026-03-03 11:{10 + idx:02d}:00"
        if role == "user":
            content = (
                "python testing database analytics orchestration metrics "
                f"message {idx}"
            )
        else:
            content = f"assistant reply {idx}"
        await db.execute(
            "INSERT INTO session_messages (session_id, role, content, created_at) "
            "VALUES (?, ?, ?, ?)",
            ("s3", role, content, ts),
        )
    await db.commit()


class TestSessionAchievementsService:
    async def test_recalculate_is_deterministic_and_idempotent(self):
        db = await _create_db()

        async def _factory():
            return db

        await _seed(db)
        service = SessionAchievementsService(_factory)

        first = await service.recalculate_session("s3")
        second = await service.recalculate_session("s3")

        first_ids = sorted(
            [item["id"] for item in first["achievements"] if item.get("unlocked")]
        )
        second_ids = sorted(
            [item["id"] for item in second["achievements"] if item.get("unlocked")]
        )
        assert first_ids == second_ids
        assert second.get("new_achievements") == []

        expected = {
            "session_builder_10_msgs",
            "deep_session_20_msgs",
            "night_owl_session",
            "week_streak_3",
            "topic_explorer",
            "comeback_session",
        }
        assert expected.issubset(set(first_ids))
        assert "first_session" not in first_ids

        cursor = await db.execute(
            "SELECT COUNT(*) FROM session_achievement_events WHERE session_id='s3'"
        )
        total_events = (await cursor.fetchone())[0]
        assert total_events == len(first_ids)

    async def test_summary_and_history_return_consistent_data(self):
        db = await _create_db()

        async def _factory():
            return db

        await _seed(db)
        service = SessionAchievementsService(_factory)
        await service.recalculate_all_sessions(batch_size=2)

        summary = await service.get_summary()
        history = await service.get_history(limit=20)

        assert summary["totals"]["sessions_total"] == 3
        assert summary["totals"]["achievements_total"] >= 8
        assert len(summary["showcase"]) == 8
        assert summary["totals"]["unlock_events_total"] == len(history["history"])

