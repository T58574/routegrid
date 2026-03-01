"""Tests for memory/db.py — connection pooling, singleton behavior, close semantics."""

from unittest.mock import patch

import aiosqlite


class TestPooledConnection:
    """Test _PooledConnection proxy behavior."""

    async def test_close_is_noop(self, test_db):
        """close() should NOT actually close the underlying connection."""
        # test_db is a _TestConnection (mirrors _PooledConnection)
        await test_db.close()
        # Connection should still work after close()
        cursor = await test_db.execute("SELECT 1")
        row = await cursor.fetchone()
        assert row == (1,)

    async def test_proxy_delegates_execute(self, test_db):
        """Proxy should delegate execute() to the real connection."""
        await test_db.execute(
            "INSERT INTO notes (title, content) VALUES (?, ?)",
            ("test", "content"),
        )
        await test_db.commit()
        cursor = await test_db.execute("SELECT title FROM notes WHERE title = 'test'")
        row = await cursor.fetchone()
        assert row is not None
        assert row[0] == "test"

    async def test_proxy_delegates_executescript(self, test_db):
        """Proxy should delegate executescript() to real connection."""
        await test_db.executescript(
            "INSERT INTO notes (title) VALUES ('script_test');"
        )
        cursor = await test_db.execute(
            "SELECT title FROM notes WHERE title = 'script_test'"
        )
        row = await cursor.fetchone()
        assert row is not None

    async def test_multiple_close_calls_safe(self, test_db):
        """Multiple close() calls should be safe (all no-ops)."""
        for _ in range(5):
            await test_db.close()
        # Still works
        cursor = await test_db.execute("SELECT 1")
        assert (await cursor.fetchone()) == (1,)


class TestConnectionPool:
    """Test get_connection() singleton pool behavior.

    These tests patch _create_raw_connection to use :memory: without
    triggering os.makedirs on an empty dirname (Windows issue).
    """

    @staticmethod
    async def _mem_connection():
        """Create a raw :memory: connection (bypasses os.makedirs)."""
        db = await aiosqlite.connect(":memory:")
        await db.execute("PRAGMA journal_mode=WAL")
        await db.execute("PRAGMA busy_timeout=5000")
        await db.execute("PRAGMA foreign_keys=ON")
        return db

    async def test_get_connection_returns_same_instance(self):
        """Multiple get_connection() calls should return wrappers around the same connection."""
        import memory.db as db_mod

        original_conn = db_mod._shared_conn
        try:
            db_mod._shared_conn = None
            with patch.object(db_mod, "_create_raw_connection", self._mem_connection):
                conn1 = await db_mod.get_connection()
                conn2 = await db_mod.get_connection()

                real1 = object.__getattribute__(conn1, "_real")
                real2 = object.__getattribute__(conn2, "_real")
                assert real1 is real2

                await db_mod.close_pool()
        finally:
            db_mod._shared_conn = original_conn

    async def test_close_pool_actually_closes(self):
        """close_pool() should close the real connection and reset state."""
        import memory.db as db_mod

        original_conn = db_mod._shared_conn
        try:
            db_mod._shared_conn = None
            with patch.object(db_mod, "_create_raw_connection", self._mem_connection):
                await db_mod.get_connection()
                assert db_mod._shared_conn is not None

                await db_mod.close_pool()
                assert db_mod._shared_conn is None
        finally:
            db_mod._shared_conn = original_conn

    async def test_reconnect_on_broken_connection(self):
        """If shared connection is broken, get_connection() should reconnect."""
        import memory.db as db_mod

        original_conn = db_mod._shared_conn
        try:
            db_mod._shared_conn = None
            with patch.object(db_mod, "_create_raw_connection", self._mem_connection):
                conn1 = await db_mod.get_connection()
                real1 = object.__getattribute__(conn1, "_real")

                # Simulate broken connection
                await real1.close()
                db_mod._shared_conn = real1

                # get_connection should detect and reconnect
                conn2 = await db_mod.get_connection()
                cursor = await conn2.execute("SELECT 1")
                row = await cursor.fetchone()
                assert row == (1,)

                await db_mod.close_pool()
        finally:
            db_mod._shared_conn = original_conn


class TestDBOperations:
    """Test high-level DB operations (save_message, get_recent_messages, etc.)."""

    async def test_save_and_get_messages(self, test_db):
        """save_message + get_recent_messages round-trip."""
        import memory.db as db_mod

        # Patch get_connection to use test_db
        async def _fake_conn():
            return test_db

        with patch.object(db_mod, "get_connection", _fake_conn):
            await db_mod.save_message("user", "Hello")
            await db_mod.save_message("assistant", "Hi there!")

            msgs = await db_mod.get_recent_messages(n=10)
            assert len(msgs) == 2
            assert msgs[0]["role"] == "user"
            assert msgs[0]["content"] == "Hello"
            assert msgs[1]["role"] == "assistant"
            assert msgs[1]["content"] == "Hi there!"

    async def test_get_recent_messages_limit(self, test_db):
        """get_recent_messages should respect the limit parameter."""
        import memory.db as db_mod

        async def _fake_conn():
            return test_db

        with patch.object(db_mod, "get_connection", _fake_conn):
            for i in range(10):
                await db_mod.save_message("user", f"Message {i}")

            msgs = await db_mod.get_recent_messages(n=3)
            assert len(msgs) == 3
            # Should be the 3 most recent, ordered oldest-first
            assert msgs[0]["content"] == "Message 7"
            assert msgs[2]["content"] == "Message 9"

    async def test_clear_session(self, test_db):
        """clear_session should delete all messages for a given session."""
        import memory.db as db_mod

        async def _fake_conn():
            return test_db

        with patch.object(db_mod, "get_connection", _fake_conn):
            await db_mod.save_message("user", "msg1", session_id="s1")
            await db_mod.save_message("user", "msg2", session_id="s1")
            await db_mod.save_message("user", "msg3", session_id="s2")

            deleted = await db_mod.clear_session("s1")
            assert deleted == 2

            # s2 should still exist
            msgs = await db_mod.get_recent_messages(n=10, session_id="s2")
            assert len(msgs) == 1
            assert msgs[0]["content"] == "msg3"

    async def test_entity_links_crud(self, test_db):
        """Test add_entity_link and get_graph_data."""
        import memory.db as db_mod

        # Add entity_links table to test_db
        await test_db.executescript("""
            CREATE TABLE IF NOT EXISTS entity_links (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_type TEXT NOT NULL,
                source_id TEXT NOT NULL,
                target_type TEXT NOT NULL,
                target_id TEXT NOT NULL,
                link_type TEXT NOT NULL,
                weight REAL DEFAULT 1.0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(source_type, source_id, target_type, target_id, link_type)
            );
        """)

        async def _fake_conn():
            return test_db

        with patch.object(db_mod, "get_connection", _fake_conn):
            await db_mod.add_entity_link("session", "s1", "topic", "python", "discusses")
            await db_mod.add_entity_link("session", "s1", "topic", "testing", "discusses")

            links = await db_mod.get_graph_data()
            assert len(links) == 2
            assert links[0]["source_type"] == "session"
            assert links[0]["target_id"] == "python"
