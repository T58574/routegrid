"""Lightweight SQL migration system for nexus.db.

Instead of Alembic, we use a simple schema_version table and sequential
migration functions. Each migration is a Python async function that receives
an aiosqlite connection.

Usage in db.py:
    from memory.migrations import run_migrations
    await run_migrations()

To add a new migration:
    1. Write an async function: async def migrate_N_description(db)
    2. Add it to MIGRATIONS list with version N
    3. The system will apply it automatically on next startup
"""

import logging
from typing import Callable, Awaitable

import aiosqlite

logger = logging.getLogger(__name__)

# Current schema version — bump when adding migrations
CURRENT_VERSION = 2

# Type alias for migration functions
MigrationFunc = Callable[[aiosqlite.Connection], Awaitable[None]]


async def _ensure_version_table(db: aiosqlite.Connection) -> None:
    """Create schema_version table if it doesn't exist."""
    await db.execute("""
        CREATE TABLE IF NOT EXISTS schema_version (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            version INTEGER NOT NULL DEFAULT 0,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    await db.execute("INSERT OR IGNORE INTO schema_version (id, version) VALUES (1, 0)")
    await db.commit()


async def _get_version(db: aiosqlite.Connection) -> int:
    """Get current schema version."""
    cursor = await db.execute("SELECT version FROM schema_version WHERE id = 1")
    row = await cursor.fetchone()
    return row[0] if row else 0


async def _set_version(db: aiosqlite.Connection, version: int) -> None:
    """Update schema version."""
    await db.execute(
        "UPDATE schema_version SET version = ?, updated_at = CURRENT_TIMESTAMP WHERE id = 1",
        (version,),
    )
    await db.commit()


# --- Migration functions ---
# Each takes an aiosqlite.Connection and performs DDL/DML changes.
# Migrations are applied IN ORDER and only if version < migration version.

async def migrate_1_add_schema_version(db: aiosqlite.Connection) -> None:
    """V1: Baseline — mark existing DB as version 1.

    This is the initial migration. All existing tables were created
    by CREATE TABLE IF NOT EXISTS in init_db(), so no DDL changes needed.
    This just establishes the versioning baseline.
    """
    # No DDL needed — the schema_version table was already created by _ensure_version_table.
    # Future migrations (v2, v3, ...) will add/alter columns here.
    logger.info("Migration v1: Established schema versioning baseline")


async def migrate_2_memory_ttl_eviction(db: aiosqlite.Connection) -> None:
    """V2: Add TTL, access tracking, and pinning to memories table.

    These columns enable:
    - TTL-based expiry (ttl_days > 0 means auto-delete after N days)
    - LFU eviction (access_count tracks usage frequency)
    - Pinning (pinned memories survive eviction and decay)
    """
    for col, typedef in [
        ("access_count", "INTEGER DEFAULT 0"),
        ("last_accessed", "TIMESTAMP DEFAULT NULL"),
        ("ttl_days", "INTEGER DEFAULT 0"),
        ("pinned", "INTEGER DEFAULT 0"),
    ]:
        try:
            await db.execute(f"ALTER TABLE memories ADD COLUMN {col} {typedef}")
        except Exception:
            pass  # Column already exists (e.g., from SQLiteBackend.initialize)
    await db.commit()
    logger.info("Migration v2: Added TTL, access tracking, pinning to memories")


# Registry of all migrations, ordered by version number.
# Format: (version, description, function)
MIGRATIONS: list[tuple[int, str, MigrationFunc]] = [
    (1, "Establish schema versioning baseline", migrate_1_add_schema_version),
    (2, "Add TTL, access tracking, pinning to memories", migrate_2_memory_ttl_eviction),
]


async def run_migrations(db: aiosqlite.Connection) -> int:
    """Run all pending migrations.

    Args:
        db: An open aiosqlite connection.

    Returns:
        Number of migrations applied.
    """
    await _ensure_version_table(db)
    current = await _get_version(db)
    applied = 0

    for version, description, func in MIGRATIONS:
        if version <= current:
            continue

        logger.info(f"Applying migration v{version}: {description}")
        try:
            await func(db)
            await _set_version(db, version)
            applied += 1
            logger.info(f"Migration v{version} applied successfully")
        except Exception as e:
            logger.error(f"Migration v{version} FAILED: {e}. Database may be in inconsistent state.")
            raise RuntimeError(f"Migration v{version} failed: {e}") from e

    if applied == 0:
        logger.debug(f"Database schema is up to date (v{current})")
    else:
        logger.info(f"Applied {applied} migration(s), schema now at v{current + applied}")

    return applied


async def get_schema_info(db: aiosqlite.Connection) -> dict:
    """Get schema version info for diagnostics."""
    await _ensure_version_table(db)
    current = await _get_version(db)
    return {
        "current_version": current,
        "latest_version": CURRENT_VERSION,
        "needs_migration": current < CURRENT_VERSION,
        "pending_count": sum(1 for v, _, _ in MIGRATIONS if v > current),
    }
