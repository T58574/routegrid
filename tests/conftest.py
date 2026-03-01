"""Shared test fixtures for NEXUS test suite.

Provides an isolated in-memory SQLite database for every test, so that
tests never touch the real nexus.db and run fully independently.
"""

import sys
from pathlib import Path

import aiosqlite
import pytest_asyncio

# Add project root to sys.path so imports work without install
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


# ── In-memory DB factory ──────────────────────────────────────────────

async def _create_test_db() -> aiosqlite.Connection:
    """Create an in-memory SQLite DB with the full NEXUS schema."""
    db = await aiosqlite.connect(":memory:")
    await db.execute("PRAGMA journal_mode=WAL")
    await db.execute("PRAGMA foreign_keys=ON")

    # Core tables (subset of memory/db.py init_db schema)
    await db.executescript("""
        CREATE TABLE IF NOT EXISTS memories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            content TEXT NOT NULL,
            category TEXT DEFAULT 'general',
            importance INTEGER DEFAULT 5,
            access_count INTEGER DEFAULT 0,
            last_accessed TIMESTAMP DEFAULT NULL,
            ttl_days INTEGER DEFAULT 0,
            pinned INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            session_id TEXT DEFAULT 'default',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
            content, category,
            content='memories', content_rowid='id'
        );

        CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
            INSERT INTO memories_fts(rowid, content, category) VALUES (new.id, new.content, new.category);
        END;
        CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
            INSERT INTO memories_fts(memories_fts, rowid, content, category) VALUES('delete', old.id, old.content, old.category);
        END;
        CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE ON memories BEGIN
            INSERT INTO memories_fts(memories_fts, rowid, content, category) VALUES('delete', old.id, old.content, old.category);
            INSERT INTO memories_fts(rowid, content, category) VALUES (new.id, new.content, new.category);
        END;

        CREATE TABLE IF NOT EXISTS notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            content TEXT DEFAULT '',
            list_name TEXT DEFAULT 'default',
            is_done INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS reminders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            text TEXT NOT NULL,
            remind_at TEXT NOT NULL,
            repeat_cron TEXT DEFAULT NULL,
            action_mode TEXT DEFAULT 'notify',
            is_done INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS core_memory (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            section TEXT NOT NULL,
            key TEXT NOT NULL,
            value TEXT NOT NULL,
            confidence REAL DEFAULT 1.0,
            source TEXT DEFAULT 'extracted',
            pinned INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(section, key)
        );

        CREATE TABLE IF NOT EXISTS semantic_facts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            subject TEXT NOT NULL,
            predicate TEXT NOT NULL,
            object TEXT NOT NULL,
            confidence REAL DEFAULT 0.8,
            source_session TEXT DEFAULT '',
            access_count INTEGER DEFAULT 0,
            last_accessed TIMESTAMP DEFAULT NULL,
            pinned INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_sf_subject ON semantic_facts(subject);

        CREATE VIRTUAL TABLE IF NOT EXISTS semantic_facts_fts USING fts5(
            subject, predicate, object,
            content='semantic_facts', content_rowid='id'
        );

        CREATE TRIGGER IF NOT EXISTS sf_ai AFTER INSERT ON semantic_facts BEGIN
            INSERT INTO semantic_facts_fts(rowid, subject, predicate, object)
                VALUES (new.id, new.subject, new.predicate, new.object);
        END;
        CREATE TRIGGER IF NOT EXISTS sf_ad AFTER DELETE ON semantic_facts BEGIN
            INSERT INTO semantic_facts_fts(semantic_facts_fts, rowid, subject, predicate, object)
                VALUES('delete', old.id, old.subject, old.predicate, old.object);
        END;
        CREATE TRIGGER IF NOT EXISTS sf_au AFTER UPDATE ON semantic_facts BEGIN
            INSERT INTO semantic_facts_fts(semantic_facts_fts, rowid, subject, predicate, object)
                VALUES('delete', old.id, old.subject, old.predicate, old.object);
            INSERT INTO semantic_facts_fts(rowid, subject, predicate, object)
                VALUES (new.id, new.subject, new.predicate, new.object);
        END;

        CREATE TABLE IF NOT EXISTS summaries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT DEFAULT 'default',
            summary TEXT NOT NULL,
            message_range TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS user_preferences (
            user_id TEXT PRIMARY KEY DEFAULT 'default',
            preferences TEXT DEFAULT '{}',
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS token_usage (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            provider TEXT,
            model TEXT,
            input_tokens INTEGER,
            output_tokens INTEGER,
            cost_usd REAL DEFAULT 0.0,
            session_id TEXT DEFAULT 'default',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
    """)
    await db.commit()
    return db


class _TestConnection:
    """Wrapper around aiosqlite.Connection that makes close() a no-op.

    Mirrors _PooledConnection behavior — tests can call close() freely
    without destroying the shared in-memory DB.
    """

    __slots__ = ("_real",)

    def __init__(self, real: aiosqlite.Connection):
        object.__setattr__(self, "_real", real)

    async def close(self):
        """No-op — same as production _PooledConnection."""

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_real"), name)


@pytest_asyncio.fixture
async def test_db():
    """Yield a fresh in-memory DB for each test.

    The DB is wrapped in _TestConnection so callers' close() is a no-op.
    Actual cleanup happens when the fixture tears down.
    """
    raw = await _create_test_db()
    wrapped = _TestConnection(raw)
    yield wrapped
    await raw.close()


@pytest_asyncio.fixture
async def db_factory(test_db):
    """Return an async factory function that always returns the test DB.

    Use this as db_factory parameter for CoreMemoryManager, FactStore, etc.
    """
    async def _factory():
        return test_db

    return _factory
