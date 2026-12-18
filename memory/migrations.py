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
CURRENT_VERSION = 8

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
    cursor = await db.execute("PRAGMA table_info(schema_version)")
    col_names = {row[1] for row in await cursor.fetchall()}
    if "updated_at" not in col_names:
        # No DEFAULT CURRENT_TIMESTAMP — SQLite rejects non-constant defaults on ADD COLUMN.
        await db.execute("ALTER TABLE schema_version ADD COLUMN updated_at TIMESTAMP")
    await db.commit()


async def _get_version(db: aiosqlite.Connection) -> int:
    """Get current schema version."""
    cursor = await db.execute("SELECT version FROM schema_version WHERE id = 1")
    row = await cursor.fetchone()
    return row[0] if row else 0


async def _set_version(db: aiosqlite.Connection, version: int) -> None:
    """Update schema version."""
    cursor = await db.execute("PRAGMA table_info(schema_version)")
    has_updated_at = any(row[1] == "updated_at" for row in await cursor.fetchall())
    if has_updated_at:
        await db.execute(
            "UPDATE schema_version SET version = ?, updated_at = CURRENT_TIMESTAMP WHERE id = 1",
            (version,),
        )
    else:
        await db.execute(
            "UPDATE schema_version SET version = ? WHERE id = 1",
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


async def migrate_3_session_achievements_tables(db: aiosqlite.Connection) -> None:
    """V3: Add session achievements unlock events and aggregate summary tables."""
    await db.executescript("""
        CREATE TABLE IF NOT EXISTS session_achievement_unlocks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            achievement_id TEXT NOT NULL,
            metrics_snapshot TEXT DEFAULT '{}',
            details TEXT DEFAULT '{}',
            unlocked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE,
            UNIQUE(session_id, achievement_id)
        );

        CREATE INDEX IF NOT EXISTS idx_sau_session
        ON session_achievement_unlocks(session_id, unlocked_at DESC);

        CREATE INDEX IF NOT EXISTS idx_sau_achievement
        ON session_achievement_unlocks(achievement_id, unlocked_at DESC);

        CREATE INDEX IF NOT EXISTS idx_sau_history
        ON session_achievement_unlocks(unlocked_at DESC, id DESC);

        CREATE INDEX IF NOT EXISTS idx_sau_session_history
        ON session_achievement_unlocks(session_id, unlocked_at DESC, id DESC);

        CREATE TABLE IF NOT EXISTS session_achievement_summary (
            session_id TEXT PRIMARY KEY,
            achievements_unlocked INTEGER DEFAULT 0,
            total_achievements INTEGER DEFAULT 0,
            message_count INTEGER DEFAULT 0,
            user_message_count INTEGER DEFAULT 0,
            assistant_message_count INTEGER DEFAULT 0,
            active_days INTEGER DEFAULT 0,
            current_streak_days INTEGER DEFAULT 0,
            best_streak_days INTEGER DEFAULT 0,
            night_messages INTEGER DEFAULT 0,
            topic_count INTEGER DEFAULT 0,
            first_message_at TEXT DEFAULT '',
            last_message_at TEXT DEFAULT '',
            computed_payload TEXT DEFAULT '{}',
            last_recomputed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_sas_recomputed
        ON session_achievement_summary(last_recomputed_at DESC);

        CREATE INDEX IF NOT EXISTS idx_sas_progress
        ON session_achievement_summary(achievements_unlocked DESC, last_recomputed_at DESC);
    """)
    await db.commit()
    logger.info("Migration v3: Added session achievements tables")


async def migrate_4_session_achievement_showcase(db: aiosqlite.Connection) -> None:
    """V4: Add final events/showcase tables for session achievement MVP."""
    await db.executescript("""
        CREATE TABLE IF NOT EXISTS session_achievement_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            achievement_id TEXT NOT NULL,
            unlocked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            metrics_json TEXT DEFAULT '{}',
            FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE,
            UNIQUE(session_id, achievement_id)
        );

        CREATE INDEX IF NOT EXISTS idx_sae_achievement
        ON session_achievement_events(achievement_id);

        CREATE INDEX IF NOT EXISTS idx_sae_unlocked_at
        ON session_achievement_events(unlocked_at DESC);

        CREATE TABLE IF NOT EXISTS session_achievement_showcase (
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
    """)
    await db.commit()
    logger.info("Migration v4: Added session achievement events and showcase tables")


async def migrate_5_session_achievement_indexes_compat(
    db: aiosqlite.Connection,
) -> None:
    """V5: Ensure unlock/summary indexes and backfill from legacy events table."""
    await db.executescript("""
        CREATE INDEX IF NOT EXISTS idx_sau_achievement
        ON session_achievement_unlocks(achievement_id, unlocked_at DESC);

        CREATE INDEX IF NOT EXISTS idx_sau_history
        ON session_achievement_unlocks(unlocked_at DESC, id DESC);

        CREATE INDEX IF NOT EXISTS idx_sau_session_history
        ON session_achievement_unlocks(session_id, unlocked_at DESC, id DESC);

        CREATE INDEX IF NOT EXISTS idx_sas_recomputed
        ON session_achievement_summary(last_recomputed_at DESC);

        CREATE INDEX IF NOT EXISTS idx_sas_progress
        ON session_achievement_summary(achievements_unlocked DESC, last_recomputed_at DESC);
    """)

    cursor = await db.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='session_achievement_events'"
    )
    has_legacy_events = await cursor.fetchone() is not None
    if has_legacy_events:
        await db.execute(
            "INSERT OR IGNORE INTO session_achievement_unlocks ("
            "session_id, achievement_id, metrics_snapshot, details, unlocked_at"
            ") "
            "SELECT session_id, achievement_id, COALESCE(metrics_json, '{}'), '{}', unlocked_at "
            "FROM session_achievement_events"
        )

    await db.commit()
    logger.info("Migration v5: Ensured session achievement indexes and legacy backfill")


async def migrate_6_orchestrator_errors(db: aiosqlite.Connection) -> None:
    """V6: Add orchestrator_errors table for per-run failure tracking with LLM analysis."""
    await db.executescript("""
        CREATE TABLE IF NOT EXISTS orchestrator_errors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            agent_name TEXT NOT NULL,
            backend TEXT NOT NULL,
            model TEXT DEFAULT '',
            error_kind TEXT NOT NULL,
            error_message TEXT NOT NULL,
            llm_analysis TEXT DEFAULT NULL,
            created_at TEXT DEFAULT (datetime('now'))
        );
        CREATE INDEX IF NOT EXISTS idx_orch_errors_run ON orchestrator_errors(run_id);
    """)
    await db.commit()
    logger.info("Migration v6: Added orchestrator_errors table")


async def migrate_7_llm_calls_table(db: aiosqlite.Connection) -> None:
    """V7: Add persistent llm_calls table for per-request diagnostics."""
    await db.executescript("""
        CREATE TABLE IF NOT EXISTS llm_calls (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT DEFAULT 'default',
            run_id TEXT DEFAULT '',
            request_id TEXT DEFAULT '',
            purpose TEXT DEFAULT 'chat',
            backend TEXT DEFAULT '',
            provider TEXT DEFAULT '',
            model TEXT DEFAULT '',
            input_tokens INTEGER DEFAULT 0,
            output_tokens INTEGER DEFAULT 0,
            latency_ms INTEGER DEFAULT 0,
            status TEXT DEFAULT 'unknown',
            error TEXT DEFAULT '',
            prompt_hash TEXT DEFAULT '',
            response_hash TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_llm_calls_created ON llm_calls(created_at);
        CREATE INDEX IF NOT EXISTS idx_llm_calls_session ON llm_calls(session_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_llm_calls_run ON llm_calls(run_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_llm_calls_status ON llm_calls(status, created_at);
    """)
    await db.commit()
    logger.info("Migration v7: Added llm_calls table")


async def migrate_8_activity_log_timeline_schema(db: aiosqlite.Connection) -> None:
    """V8: Align activity_log with timeline.py (type/title/metadata columns).

    Older init_schema used action/details; timeline.log_activity expects type/title/...
    CREATE TABLE IF NOT EXISTS never upgraded existing DBs, causing 'no such column: type'.
    """
    cursor = await db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='activity_log'"
    )
    if await cursor.fetchone() is None:
        await db.commit()
        return

    cursor = await db.execute("PRAGMA table_info(activity_log)")
    col_names = {row[1] for row in await cursor.fetchall()}

    if "type" in col_names:
        await db.executescript("""
            CREATE INDEX IF NOT EXISTS idx_activity_log_type ON activity_log(type);
            CREATE INDEX IF NOT EXISTS idx_activity_log_created ON activity_log(created_at);
        """)
        await db.commit()
        logger.info(
            "Migration v8: activity_log already has timeline columns; ensured indexes"
        )
        return

    if "action" not in col_names:
        await db.commit()
        logger.warning(
            "Migration v8: activity_log exists but has neither type nor action; skipping"
        )
        return

    await db.executescript("""
        CREATE TABLE _activity_log_mig (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            type TEXT NOT NULL,
            title TEXT NOT NULL,
            metadata TEXT DEFAULT '{}',
            tokens_used INTEGER DEFAULT 0,
            cost_usd REAL DEFAULT 0.0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        INSERT INTO _activity_log_mig (id, type, title, metadata, tokens_used, cost_usd, created_at)
        SELECT id,
               COALESCE(action, ''),
               COALESCE(action, ''),
               COALESCE(details, '{}'),
               0,
               0.0,
               created_at
        FROM activity_log;
        DROP TABLE activity_log;
        ALTER TABLE _activity_log_mig RENAME TO activity_log;
        CREATE INDEX IF NOT EXISTS idx_activity_log_type ON activity_log(type);
        CREATE INDEX IF NOT EXISTS idx_activity_log_created ON activity_log(created_at);
    """)
    await db.commit()
    logger.info(
        "Migration v8: Rebuilt activity_log for timeline schema (action/details -> type/title)"
    )


# Registry of all migrations, ordered by version number.
# Format: (version, description, function)
MIGRATIONS: list[tuple[int, str, MigrationFunc]] = [
    (1, "Establish schema versioning baseline", migrate_1_add_schema_version),
    (2, "Add TTL, access tracking, pinning to memories", migrate_2_memory_ttl_eviction),
    (3, "Add session achievements tables", migrate_3_session_achievements_tables),
    (
        4,
        "Add session achievement events + showcase tables",
        migrate_4_session_achievement_showcase,
    ),
    (
        5,
        "Ensure session achievement indexes + legacy backfill",
        migrate_5_session_achievement_indexes_compat,
    ),
    (6, "Add orchestrator_errors table", migrate_6_orchestrator_errors),
    (7, "Add llm_calls table", migrate_7_llm_calls_table),
    (
        8,
        "Align activity_log with timeline schema",
        migrate_8_activity_log_timeline_schema,
    ),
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
            logger.error(
                f"Migration v{version} FAILED: {e}. Database may be in inconsistent state."
            )
            raise RuntimeError(f"Migration v{version} failed: {e}") from e

    if applied == 0:
        logger.debug(f"Database schema is up to date (v{current})")
    else:
        logger.info(
            f"Applied {applied} migration(s), schema now at v{current + applied}"
        )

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
