"""SQLite connection pool and database initialization.

Split structure:
  - db.py (this file) — pool, get_connection, close_pool, init_db
  - schema.py — CREATE TABLE/INDEX/TRIGGER statements
  - queries.py — CRUD functions (save_message, get_recent_messages, etc.)
  - seed.py — seed data (_SEED_IMPROVEMENTS + seed_improvements)

All public names are re-exported here for backward compatibility.
"""

import asyncio
import logging
import os

import aiosqlite

from config import get_db_path

logger = logging.getLogger(__name__)

DB_PATH = str(get_db_path())

# Serialize DB writes to avoid "database is locked" errors.
# Read-only functions don't need this lock (WAL mode supports concurrent reads).
_db_lock = asyncio.Lock()


# ── Singleton connection pool ──
# All DB access reuses one persistent connection (WAL mode + busy_timeout).
# _PooledConnection wraps the real connection so that callers' `await db.close()`
# is a no-op — the actual connection stays alive until `close_pool()` at shutdown.

_shared_conn: aiosqlite.Connection | None = None
_conn_lock = asyncio.Lock()


class _PooledConnection:
    """Proxy that makes close() a no-op for the shared connection."""

    __slots__ = ("_real",)

    def __init__(self, real: aiosqlite.Connection):
        object.__setattr__(self, "_real", real)

    async def close(self):
        """No-op: shared connection is closed only via close_pool()."""

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_real"), name)


async def _create_raw_connection() -> aiosqlite.Connection:
    """Create a new raw aiosqlite connection with WAL mode and busy timeout."""
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    db = await aiosqlite.connect(DB_PATH)
    await db.execute("PRAGMA journal_mode=WAL")
    await db.execute("PRAGMA wal_autocheckpoint=1000")
    await db.execute("PRAGMA busy_timeout=5000")
    await db.execute("PRAGMA foreign_keys=ON")
    return db


async def get_connection() -> aiosqlite.Connection:
    """Return a pooled connection (lazy singleton)."""
    global _shared_conn
    async with _conn_lock:
        if _shared_conn is None:
            _shared_conn = await _create_raw_connection()
        else:
            try:
                await _shared_conn.execute("SELECT 1")
            except Exception:
                logger.warning("Shared DB connection lost, reconnecting")
                try:
                    await _shared_conn.close()
                except Exception:
                    pass
                _shared_conn = await _create_raw_connection()
    return _PooledConnection(_shared_conn)


async def close_pool() -> None:
    """Close the shared connection. Call on application shutdown."""
    global _shared_conn
    async with _conn_lock:
        if _shared_conn is not None:
            try:
                await _shared_conn.close()
            except Exception:
                pass
            _shared_conn = None
            logger.info("Shared DB connection closed")


async def init_db() -> None:
    """Initialize database schema, run migrations, seed data."""
    from memory.schema import init_schema
    from memory.seed import seed_improvements

    db = await get_connection()
    try:
        await init_schema(db)

        # Run schema migrations (v1, v2, ...)
        from memory.migrations import run_migrations

        await run_migrations(db)
    finally:
        await db.close()

    from memory.timeline import create_timeline_table

    await create_timeline_table()

    # Seed hardcoded improvements on first run
    await seed_improvements()

    # Seed relationship state singleton
    db2 = await get_connection()
    try:
        await db2.execute("INSERT OR IGNORE INTO relationship_state (id) VALUES (1)")
        await db2.commit()
    finally:
        await db2.close()


# ── Backward-compatible re-exports ──
# Existing code does `from memory.db import save_message, get_graph_data, ...`
# These now live in memory.queries and memory.seed but are re-exported here.

from memory.queries import (  # noqa: E402, F401
    save_message,
    get_recent_messages,
    clear_session,
    add_entity_link,
    get_graph_data,
    get_node_links,
    delete_session_links,
    cleanup_old_data,
)
from memory.seed import seed_improvements  # noqa: E402, F401
