"""Database schema — all CREATE TABLE/INDEX/TRIGGER/FTS statements."""

import logging

logger = logging.getLogger(__name__)


async def init_schema(db) -> None:
    """Create all tables, indices, triggers, and FTS5 virtual tables."""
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

        -- Extraction log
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

        -- Soul reflections
        CREATE TABLE IF NOT EXISTS soul_reflections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            reflection_type TEXT NOT NULL,
            content TEXT NOT NULL,
            applied_changes TEXT DEFAULT '{}',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        -- Activity log (must match memory/timeline.py — log_activity / get_timeline)
        CREATE TABLE IF NOT EXISTS activity_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            type TEXT NOT NULL,
            title TEXT NOT NULL,
            metadata TEXT DEFAULT '{}',
            tokens_used INTEGER DEFAULT 0,
            cost_usd REAL DEFAULT 0.0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        -- Performance indices
        CREATE INDEX IF NOT EXISTS idx_llm_calls_created ON llm_calls(created_at);
        CREATE INDEX IF NOT EXISTS idx_llm_calls_session ON llm_calls(session_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_llm_calls_run ON llm_calls(run_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_llm_calls_status ON llm_calls(status, created_at);
        CREATE INDEX IF NOT EXISTS idx_token_usage_created ON token_usage(created_at);
        CREATE INDEX IF NOT EXISTS idx_token_usage_provider ON token_usage(provider, created_at);
        CREATE INDEX IF NOT EXISTS idx_token_usage_session ON token_usage(session_id);
<<<<<<< HEAD
        -- idx_activity_log_type: omit here — legacy DBs lack `type` until migrate_8 runs;
        -- migration 8 + create_timeline_table() add it after schema upgrade.
        CREATE INDEX IF NOT EXISTS idx_activity_log_created ON activity_log(created_at);
=======
>>>>>>> 8108ea81a5fbd8a5342420f5bbdf30c9e1d24cd2
        CREATE INDEX IF NOT EXISTS idx_content_items_feed ON content_items(feed_name, created_at);
        CREATE INDEX IF NOT EXISTS idx_conversations_session ON conversations(session_id, id);
    """)
    await db.commit()
    logger.info("Database tables initialized")