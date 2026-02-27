import asyncio
import logging
import aiosqlite
import os

logger = logging.getLogger(__name__)

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "nexus.db")

# Serialize DB access to avoid "database is locked" errors
_db_lock = asyncio.Lock()


async def get_connection() -> aiosqlite.Connection:
    """Get a database connection with WAL mode enabled."""
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    db = await aiosqlite.connect(DB_PATH)
    await db.execute("PRAGMA journal_mode=WAL")
    await db.execute("PRAGMA wal_autocheckpoint=1000")
    await db.execute("PRAGMA foreign_keys=ON")
    return db


async def init_db() -> None:
    """Initialize database tables and FTS5 index."""
    db = await get_connection()
    try:
        await db.executescript("""
            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                content TEXT NOT NULL,
                category TEXT DEFAULT 'general',
                importance INTEGER DEFAULT 5,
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
                content,
                category,
                content='memories',
                content_rowid='id'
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

            CREATE TABLE IF NOT EXISTS user_patterns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pattern_type TEXT NOT NULL,
                pattern_key TEXT NOT NULL,
                pattern_data TEXT NOT NULL,
                frequency INTEGER DEFAULT 1,
                confidence REAL DEFAULT 0.0,
                last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS monitor_configs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                monitor_type TEXT UNIQUE NOT NULL,
                config TEXT NOT NULL,
                enabled INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS monitor_alerts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                monitor_type TEXT NOT NULL,
                alert_key TEXT NOT NULL,
                alert_data TEXT NOT NULL,
                delivered INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS feed_configs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                feed_name TEXT NOT NULL UNIQUE,
                config TEXT NOT NULL DEFAULT '{}',
                enabled INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS content_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                feed_name TEXT NOT NULL,
                item_id TEXT NOT NULL,
                title TEXT NOT NULL,
                body TEXT,
                url TEXT,
                image_url TEXT,
                tags TEXT,
                delivered INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(feed_name, item_id)
            );

            CREATE TABLE IF NOT EXISTS mood_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                score INTEGER NOT NULL,
                note TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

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

            CREATE INDEX IF NOT EXISTS idx_session_messages_session ON session_messages(session_id);

            CREATE TABLE IF NOT EXISTS prompts (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'system',
                content TEXT NOT NULL DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS macros (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                trigger_phrase TEXT DEFAULT '',
                actions TEXT DEFAULT '[]',
                active INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS custom_habit_rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                pattern TEXT NOT NULL,
                topic TEXT NOT NULL,
                active INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS app_state (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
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

            CREATE TABLE IF NOT EXISTS budget_limits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                provider TEXT UNIQUE NOT NULL,
                day_limit_usd REAL DEFAULT 0.0,
                month_limit_usd REAL DEFAULT 0.0,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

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
        await db.commit()
        logger.info("Database initialized")
    finally:
        await db.close()

    from memory.timeline import create_timeline_table
    await create_timeline_table()


async def save_message(role: str, content: str, session_id: str = "default") -> None:
    """Save a single message to the conversations table."""
    async with _db_lock:
        db = await get_connection()
        try:
            await db.execute(
                "INSERT INTO conversations (role, content, session_id) VALUES (?, ?, ?)",
                (role, content, session_id),
            )
            await db.commit()
        finally:
            await db.close()


async def get_recent_messages(n: int = 20, session_id: str = "default") -> list[dict]:
    """Get the N most recent messages for a session, ordered oldest-first."""
    async with _db_lock:
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT role, content, created_at FROM conversations "
                "WHERE session_id = ? ORDER BY id DESC LIMIT ?",
                (session_id, n),
            )
            rows = await cursor.fetchall()
            return [
                {"role": row[0], "content": row[1], "created_at": row[2]}
                for row in reversed(rows)
            ]
        finally:
            await db.close()


async def clear_session(session_id: str = "default") -> int:
    """Delete all messages for a session. Returns count of deleted rows."""
    async with _db_lock:
        db = await get_connection()
        try:
            cursor = await db.execute(
                "DELETE FROM conversations WHERE session_id = ?", (session_id,)
            )
            await db.commit()
            return cursor.rowcount
        finally:
            await db.close()


async def add_entity_link(source_type: str, source_id: str, target_type: str, target_id: str, link_type: str, weight: float = 1.0):
    async with _db_lock:
        db = await get_connection()
        try:
            await db.execute(
                "INSERT OR IGNORE INTO entity_links (source_type,source_id,target_type,target_id,link_type,weight) VALUES (?,?,?,?,?,?)",
                (source_type, source_id, target_type, target_id, link_type, weight)
            )
            await db.commit()
        finally:
            await db.close()


async def get_graph_data() -> list[dict]:
    async with _db_lock:
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT source_type,source_id,target_type,target_id,link_type,weight FROM entity_links"
            )
            rows = await cursor.fetchall()
            keys = ("source_type", "source_id", "target_type", "target_id", "link_type", "weight")
            return [dict(zip(keys, row)) for row in rows]
        finally:
            await db.close()


async def get_node_links(node_type: str, node_id: str) -> list[dict]:
    async with _db_lock:
        db = await get_connection()
        try:
            cursor = await db.execute(
                """SELECT source_type,source_id,target_type,target_id,link_type,weight FROM entity_links
                   WHERE (source_type=? AND source_id=?) OR (target_type=? AND target_id=?)""",
                (node_type, node_id, node_type, node_id)
            )
            rows = await cursor.fetchall()
            keys = ("source_type", "source_id", "target_type", "target_id", "link_type", "weight")
            return [dict(zip(keys, row)) for row in rows]
        finally:
            await db.close()


async def delete_session_links(session_id: str):
    async with _db_lock:
        db = await get_connection()
        try:
            await db.execute(
                "DELETE FROM entity_links WHERE (source_type='session' AND source_id=?) OR (target_type='session' AND target_id=?)",
                (session_id, session_id)
            )
            await db.commit()
        finally:
            await db.close()


async def cleanup_old_data(days_conversations: int = 90, days_content: int = 30, days_timeline: int = 60) -> dict:
    """Archive old data to keep the database lean. Returns counts of deleted rows."""
    async with _db_lock:
        db = await get_connection()
        try:
            counts = {}

            # Delete old session messages (keep sessions themselves)
            cur = await db.execute(
                "DELETE FROM session_messages WHERE session_id IN "
                "(SELECT id FROM sessions WHERE created_at < datetime('now', ?))",
                (f'-{days_conversations} days',),
            )
            counts['session_messages'] = cur.rowcount

            # Delete old content items (feed cache)
            cur = await db.execute(
                "DELETE FROM content_items WHERE created_at < datetime('now', ?)",
                (f'-{days_content} days',),
            )
            counts['content_items'] = cur.rowcount

            # Delete old activity log entries
            cur = await db.execute(
                "DELETE FROM activity_log WHERE created_at < datetime('now', ?)",
                (f'-{days_timeline} days',),
            )
            counts['activity_log'] = cur.rowcount

            # Delete old token usage records (keep 90 days)
            cur = await db.execute(
                "DELETE FROM token_usage WHERE created_at < datetime('now', '-90 days')"
            )
            counts['token_usage'] = cur.rowcount

            # Delete old monitor alerts
            cur = await db.execute(
                "DELETE FROM monitor_alerts WHERE created_at < datetime('now', '-30 days')"
            )
            counts['monitor_alerts'] = cur.rowcount

            await db.commit()
            return counts
        finally:
            await db.close()
