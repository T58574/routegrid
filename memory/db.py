import asyncio
import logging
import aiosqlite
import os

from config import get_db_path

logger = logging.getLogger(__name__)

DB_PATH = str(get_db_path())

# Serialize DB access to avoid "database is locked" errors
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
    """Get the shared pooled connection. Callers' close() is a no-op.

    WAL mode allows concurrent reads. busy_timeout prevents 'database is locked'
    errors. Single shared connection eliminates connection churn (~3 new
    connections per turn → 1 persistent connection for the entire session).
    """
    global _shared_conn
    async with _conn_lock:
        if _shared_conn is None:
            _shared_conn = await _create_raw_connection()
            logger.debug("Created shared DB connection")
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

            CREATE TABLE IF NOT EXISTS orchestrator_runs (
                id TEXT PRIMARY KEY,
                session_id TEXT,
                mode TEXT NOT NULL,
                goal TEXT NOT NULL,
                agents_json TEXT DEFAULT '[]',
                max_rounds INTEGER DEFAULT 3,
                status TEXT DEFAULT 'running',
                final_output TEXT DEFAULT '',
                error_message TEXT DEFAULT '',
                steps_count INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_orchestrator_runs_session
            ON orchestrator_runs(session_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS orchestrator_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                payload TEXT DEFAULT '{}',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (run_id) REFERENCES orchestrator_runs(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_orchestrator_events_run
            ON orchestrator_events(run_id, id);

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

            CREATE TABLE IF NOT EXISTS improvement_plans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                module_id TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT,
                priority TEXT DEFAULT 'medium',
                effort TEXT DEFAULT 'medium',
                category TEXT,
                status TEXT DEFAULT 'pending',
                source TEXT DEFAULT 'ai',
                created_at TEXT DEFAULT (datetime('now')),
                updated_at TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS gam_projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                git_path TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(name)
            );

            CREATE TABLE IF NOT EXISTS gam_profile (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER NOT NULL,
                xp INTEGER DEFAULT 0,
                level INTEGER DEFAULT 1,
                streak_current INTEGER DEFAULT 0,
                streak_best INTEGER DEFAULT 0,
                last_active_date TEXT,
                total_commits INTEGER DEFAULT 0,
                total_lines INTEGER DEFAULT 0,
                features INTEGER DEFAULT 0,
                bugfixes INTEGER DEFAULT 0,
                refactors INTEGER DEFAULT 0,
                FOREIGN KEY(project_id) REFERENCES gam_projects(id),
                UNIQUE(project_id)
            );

            CREATE TABLE IF NOT EXISTS gam_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER NOT NULL,
                commit_hash TEXT NOT NULL,
                event_type TEXT DEFAULT 'commit',
                xp_earned INTEGER DEFAULT 0,
                lines_changed INTEGER DEFAULT 0,
                files_changed INTEGER DEFAULT 0,
                commit_date TEXT,
                details TEXT DEFAULT '{}',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(project_id, commit_hash)
            );

            CREATE TABLE IF NOT EXISTS gam_achievements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER NOT NULL,
                achievement_id TEXT NOT NULL,
                unlocked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                details TEXT DEFAULT '{}',
                UNIQUE(project_id, achievement_id)
            );

            -- Core Memory (self-editable, always in context)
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

            -- Semantic Facts (subject-predicate-object triples)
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
                content='semantic_facts',
                content_rowid='id'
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

            -- Extraction log (tracks processed messages)
            CREATE TABLE IF NOT EXISTS extraction_log (
                session_id TEXT NOT NULL,
                message_id INTEGER,
                facts_extracted INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(session_id, message_id)
            );

            -- Relationship state (singleton)
            CREATE TABLE IF NOT EXISTS relationship_state (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                interaction_count INTEGER DEFAULT 0,
                first_interaction TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                total_messages INTEGER DEFAULT 0,
                total_sessions INTEGER DEFAULT 0,
                trust_level REAL DEFAULT 0.5,
                familiarity REAL DEFAULT 0.0,
                topics_json TEXT DEFAULT '{}',
                milestones_json TEXT DEFAULT '[]',
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );

            -- Soul reflections (nightly self-introspection log)
            CREATE TABLE IF NOT EXISTS soul_reflections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reflection_type TEXT NOT NULL,
                content TEXT NOT NULL,
                applied_changes TEXT DEFAULT '{}',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
        """)
        await db.commit()
        logger.info("Database tables initialized")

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


_SEED_IMPROVEMENTS = [
    ("core", "Multi-user support", "Replace asyncio.Lock single-user model with per-session contexts and isolated conversation histories", "medium", "high", "feature"),
    ("core", "Persistent sub-agent results", "Cache parallel sub-agent results in memory so follow-up questions can reuse them without re-running", "low", "medium", "optimization"),
    ("core", "Self-correction budget per task", "Reset correction budget per conversation turn instead of per session to allow more recovery in long sessions", "medium", "low", "fix"),
    ("providers", "Streaming tool calls", "Support streaming responses even when tool use is active — currently switches to non-streaming on tool-bearing turns", "medium", "high", "feature"),
    ("providers", "Cost tracking per provider", "Track estimated token cost per provider and expose in /api/models — useful for quota-aware routing", "low", "medium", "feature"),
    ("providers", "Provider health dashboard", "Expose real-time latency and error rate metrics per provider for smarter routing decisions", "low", "medium", "feature"),
    ("tools", "Tool result caching", "Cache read-only tool results (file reads, system info) for a short TTL to reduce redundant I/O in multi-step plans", "low", "low", "optimization"),
    ("tools", "Tool usage analytics", "Track which tools are used most/least per session and expose via API for UI display", "low", "low", "feature"),
    ("tools", "Test coverage for tools", "Add unit tests for core tools — notes, reminders, file management. Currently zero test coverage.", "high", "medium", "quality"),
    ("audio", "Wake word detection", "Add always-on wake word (e.g. 'Hey NEXUS') using a local lightweight model like openWakeWord", "medium", "high", "feature"),
    ("audio", "Streaming TTS playback", "Stream TTS audio as it's generated rather than waiting for full synthesis — reduces perceived latency", "medium", "medium", "optimization"),
    ("audio", "Voice activity detection", "Add VAD to auto-stop recording on silence instead of requiring manual stop", "medium", "medium", "feature"),
    ("memory", "Vector embeddings", "Add optional embedding-based semantic search alongside FTS5 for better fuzzy recall of related memories", "medium", "high", "feature"),
    ("memory", "Memory decay / aging", "Implement confidence decay over time for memories not reinforced — prevents stale facts from dominating context", "low", "medium", "feature"),
    ("memory", "Memory categories UI", "Expose memory categories in Web UI with filtering and bulk delete by category", "low", "low", "ux"),
    ("interfaces", "REST API versioning", "Add /api/v1/ prefix with backward-compatible versioning before the API surface grows further", "low", "low", "architecture"),
    ("interfaces", "WebSocket reconnection", "Frontend should auto-reconnect on WS disconnect with exponential backoff", "medium", "low", "fix"),
    ("interfaces", "API rate limiting", "Add per-IP rate limiting on expensive endpoints (/api/chat/image) to prevent abuse", "medium", "low", "security"),
    ("symbiont", "Proactive suggestions", "Push unsolicited suggestions to chat based on habit patterns", "medium", "high", "feature"),
    ("symbiont", "Custom monitor plugins", "Allow defining custom monitors via YAML config without writing Python code", "low", "high", "feature"),
    ("symbiont", "Feed summarization", "LLM-summarize feed items daily into a digest rather than showing raw items", "low", "medium", "feature"),
    ("scheduler", "Job history / audit log", "Persist scheduler job execution history with outcomes to SQLite for debugging missed jobs", "low", "low", "observability"),
    ("scheduler", "Dynamic job scheduling via chat", "Allow scheduling recurring jobs via natural language in chat", "medium", "medium", "feature"),
    ("mcp_client", "MCP server health checks", "Ping MCP servers periodically and auto-disable unreachable ones to avoid tool call failures", "medium", "low", "reliability"),
    ("mcp_client", "Tool result sandboxing", "Run MCP tool results through stricter prompt injection filtering beyond current prefix tagging", "high", "medium", "security"),
    ("mcp_client", "MCP server discovery", "Support automatic discovery of local MCP servers via a well-known registry or local socket", "low", "high", "feature"),
    ("web", "Mobile responsive layout", "Web UI is desktop-only — add responsive breakpoints for tablet/phone use", "medium", "medium", "ux"),
    ("web", "Conversation export", "Allow exporting chat history as Markdown or JSON from the UI", "low", "low", "feature"),
    ("web", "Keyboard shortcuts", "Add keyboard shortcuts for common actions: new chat, toggle voice, submit message", "low", "low", "ux"),
    ("cli", "Interactive config wizard", "Replace manual .env editing with an interactive TUI wizard for first-time setup", "medium", "medium", "ux"),
    ("cli", "Health check command", "Add 'python main.py check' that validates all API keys, DB integrity, and dependency availability", "medium", "low", "devex"),
    ("data", "Config hot-reload", "Watch models.yaml and mcp_servers.yaml for changes and reload without restart using watchdog", "medium", "medium", "devex"),
    ("data", "DB migrations", "Add Alembic or simple versioned migration scripts instead of relying on CREATE TABLE IF NOT EXISTS everywhere", "high", "medium", "quality"),
    ("data", "Config validation on startup", "Validate models.yaml schema on startup and surface errors clearly instead of cryptic runtime failures", "medium", "low", "quality"),
    ("utils", "Translation caching", "Cache RU→EN translations for identical inputs to avoid redundant Google Translate API calls in repeated queries", "low", "low", "optimization"),
    ("utils", "Offline translation fallback", "Fall back to a local model (e.g. argostranslate) when Google Translate is unavailable instead of passing raw Cyrillic to LLM", "medium", "medium", "reliability"),
]


async def seed_improvements():
    """Insert seed improvements into DB on first run (when table is empty)."""
    db = await get_connection()
    try:
        cursor = await db.execute("SELECT COUNT(*) FROM improvement_plans")
        (count,) = await cursor.fetchone()
        if count > 0:
            return
        for module_id, title, desc, priority, effort, category in _SEED_IMPROVEMENTS:
            await db.execute(
                "INSERT INTO improvement_plans (module_id, title, description, priority, effort, category, source) "
                "VALUES (?, ?, ?, ?, ?, ?, 'seed')",
                (module_id, title, desc, priority, effort, category),
            )
        await db.commit()
        logger.info("Seeded %d improvement plans", len(_SEED_IMPROVEMENTS))
    finally:
        await db.close()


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
