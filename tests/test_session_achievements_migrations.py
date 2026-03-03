import aiosqlite

from memory.migrations import get_schema_info, run_migrations


class TestSessionAchievementMigrations:
    async def test_migration_is_idempotent_and_creates_tables(self):
        db = await aiosqlite.connect(":memory:")
        await db.execute("PRAGMA foreign_keys=ON")
        await db.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY)")
        await db.commit()

        applied_first = await run_migrations(db)
        applied_second = await run_migrations(db)
        schema = await get_schema_info(db)

        assert applied_first >= 1
        assert applied_second == 0
        assert schema["needs_migration"] is False

        cursor = await db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name IN ('session_achievement_events', 'session_achievement_showcase') "
            "ORDER BY name"
        )
        tables = [row[0] for row in await cursor.fetchall()]
        assert tables == [
            "session_achievement_events",
            "session_achievement_showcase",
        ]

        await db.close()

