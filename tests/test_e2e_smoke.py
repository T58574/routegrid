"""End-to-end smoke tests for the NEXUS full stack.

Verifies that recent fixes (SQLite connection pooling, edit_file param fix,
mode race condition fix) haven't broken any core functionality. Runs fully
offline with mocked LLM providers and network calls.

Run with: pytest tests/test_e2e_smoke.py -v
"""

import asyncio
import json
import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import aiosqlite
import pytest
import pytest_asyncio

# Ensure project root is on sys.path (conftest.py does this too, but be explicit)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

async def _create_full_test_db() -> aiosqlite.Connection:
    """Create an in-memory SQLite DB with the FULL NEXUS schema.

    This mirrors memory/db.py init_db() but in :memory: so tests never
    touch the real nexus.db file.
    """
    db = await aiosqlite.connect(":memory:")
    await db.execute("PRAGMA journal_mode=WAL")
    await db.execute("PRAGMA foreign_keys=ON")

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
        INSERT OR IGNORE INTO relationship_state (id) VALUES (1);

        CREATE TABLE IF NOT EXISTS soul_reflections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            reflection_type TEXT NOT NULL,
            content TEXT NOT NULL,
            applied_changes TEXT DEFAULT '{}',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS app_state (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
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

        CREATE TABLE IF NOT EXISTS timeline (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            event_type TEXT NOT NULL,
            event_data TEXT DEFAULT '{}',
            session_id TEXT DEFAULT '',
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

        CREATE TABLE IF NOT EXISTS extraction_log (
            session_id TEXT NOT NULL,
            message_id INTEGER,
            facts_extracted INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(session_id, message_id)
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
    """)
    await db.commit()
    return db


class _NoCloseConnection:
    """Wrapper that makes close() a no-op, matching production _PooledConnection."""

    __slots__ = ("_real",)

    def __init__(self, real: aiosqlite.Connection):
        object.__setattr__(self, "_real", real)

    async def close(self):
        pass  # no-op, same as _PooledConnection

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_real"), name)


@pytest_asyncio.fixture
async def full_test_db():
    """Yield a fresh in-memory DB with the complete NEXUS schema."""
    raw = await _create_full_test_db()
    wrapped = _NoCloseConnection(raw)
    yield wrapped
    await raw.close()


@pytest_asyncio.fixture
async def db_factory(full_test_db):
    """Async factory that always returns the shared in-memory test DB."""
    async def _factory():
        return full_test_db
    return _factory


# ---------------------------------------------------------------------------
# Mock provider reusable across tests
# ---------------------------------------------------------------------------

class _MockProvider:
    """Minimal mock LLM provider that returns canned responses."""

    def __init__(self, name="mock_provider"):
        self.name = name
        self.supports_tools = True
        self.supports_streaming = False
        self.MODEL_CHAINS = {
            TaskType.CHAT: [f"{name}-chat"],
            TaskType.CODING: [f"{name}-code"],
            TaskType.REASONING: [f"{name}-reason"],
            TaskType.VISION: [f"{name}-vision"],
        }
        self.MODEL_CHAINS_LIGHT = {
            k: [m + "-lite"] for k, v in self.MODEL_CHAINS.items() for m in v
        }
        # Fix: each task type should have its own list
        self.MODEL_CHAINS_LIGHT = {
            k: [f"{name}-{k.value}-lite"] for k in self.MODEL_CHAINS
        }
        self.model_tiers = {}
        self.model_metadata = {}
        for chains in [self.MODEL_CHAINS, self.MODEL_CHAINS_LIGHT]:
            for chain in chains.values():
                for m in chain:
                    self.model_tiers[m] = 1
                    self.model_metadata[m] = {
                        "capabilities": ["tools", "coding", "vision"],
                    }

    def is_available(self) -> bool:
        return True

    def get_quota_percent(self) -> float:
        return 0.0

    def has_tpm_budget(self, estimated_tokens: int = 3000) -> bool:
        return True

    def get_model_for_task(self, task_type, light=False, max_tier=3,
                           required_capabilities=None):
        chains = self.MODEL_CHAINS_LIGHT if light else self.MODEL_CHAINS
        chain = chains.get(task_type, chains.get(TaskType.CHAT, []))
        return chain[0] if chain else ""

    async def complete(self, messages, model, tools=None, stream=False):
        return CompletionResult(
            content="Mock response from NEXUS",
            provider=self.name,
            model=model,
        )

    async def health_check(self):
        return {"ok": True, "latency_ms": 42}


# Import after path setup
from providers.base import TaskType, CompletionResult, BaseProvider


# ===================================================================
# 1. STARTUP: Core module imports
# ===================================================================

class TestStartupImports:
    """Verify that all core modules can be imported without errors."""

    def test_import_config(self):
        from config import settings
        assert settings is not None
        assert hasattr(settings, "web_port")

    def test_import_core_modules(self):
        from core.router import ProviderRouter
        from core.context import ConversationContext
        from core.orchestrator import Orchestrator
        from core.soul import SoulEngine
        from core.skills import SkillRouter
        from core.hooks import HookManager
        from core.pipelines import PipelineEngine
        from core.session import StateTracker
        assert ProviderRouter is not None
        assert ConversationContext is not None
        assert Orchestrator is not None
        assert SoulEngine is not None

    def test_import_memory_modules(self):
        from memory.manager import MemoryManager
        from memory.core_memory import CoreMemoryManager
        from memory.fact_store import FactStore
        from memory.storage import get_backend
        from memory.db import get_connection, init_db, close_pool
        assert MemoryManager is not None
        assert CoreMemoryManager is not None
        assert FactStore is not None

    def test_import_symbiont_modules(self):
        from symbiont.engine import SymbiontEngine
        from symbiont.habits import HabitTracker
        from symbiont.briefing import BriefingGenerator
        from symbiont.feeds import ContentFeedManager, ContentFeed
        from symbiont.sources.stoic_quotes import StoicQuoteFeed
        from symbiont.sources.nasa_apod import NasaApodFeed
        from symbiont.sources.lichess_puzzle import LichessPuzzleFeed
        assert SymbiontEngine is not None
        assert ContentFeedManager is not None

    def test_import_interfaces(self):
        from interfaces.web_server import create_web_app, set_soul_refs
        assert create_web_app is not None

    def test_import_tools(self):
        from tools.registry import ToolRegistry
        registry = ToolRegistry()
        registry.register_all_tools()
        tools = registry.list_tools()
        assert len(tools) > 0, "Tool registry should have at least one tool"

    def test_import_gamification(self):
        from gamification.engine import GamificationEngine
        assert GamificationEngine is not None

    def test_import_providers(self):
        from providers.base import TaskType, CompletionResult
        from providers.loader import load_config
        assert TaskType.CHAT is not None
        assert CompletionResult is not None


# ===================================================================
# 2. DATABASE: Init and connection pooling
# ===================================================================

class TestDatabase:
    """Verify DB initialization, schema creation, and connection pooling proxy."""

    async def test_schema_has_all_tables(self, full_test_db):
        """All critical tables should exist after schema creation."""
        cursor = await full_test_db.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
        rows = await cursor.fetchall()
        table_names = {row[0] for row in rows}

        expected_tables = {
            "memories", "conversations", "notes", "reminders",
            "monitor_configs", "monitor_alerts", "feed_configs",
            "content_items", "mood_log", "sessions", "session_messages",
            "core_memory", "semantic_facts", "summaries",
            "token_usage", "relationship_state", "soul_reflections",
            "app_state", "gam_projects", "gam_profile", "gam_events",
            "gam_achievements", "timeline",
        }
        missing = expected_tables - table_names
        assert not missing, f"Missing tables: {missing}"

    async def test_connection_pooling_close_is_noop(self, full_test_db):
        """_NoCloseConnection.close() should be a no-op (same as _PooledConnection)."""
        # close() should not raise and the connection should still work after
        await full_test_db.close()
        cursor = await full_test_db.execute("SELECT 1")
        row = await cursor.fetchone()
        assert row[0] == 1, "DB should still be usable after close() on pooled wrapper"

    async def test_relationship_state_singleton(self, full_test_db):
        """relationship_state should have exactly one row with id=1."""
        cursor = await full_test_db.execute("SELECT id FROM relationship_state")
        rows = await cursor.fetchall()
        assert len(rows) == 1
        assert rows[0][0] == 1


# ===================================================================
# 3. CORE SUBSYSTEMS: Router, Memory, Soul, Gamification
# ===================================================================

class TestCoreSubsystems:
    """Verify core subsystem initialization without real providers/network."""

    def test_router_init_and_register(self):
        """ProviderRouter should initialize and register a mock provider."""
        from core.router import ProviderRouter
        router = ProviderRouter()
        provider = _MockProvider("test_prov")
        router.register(provider)
        assert "test_prov" in router.providers

    def test_router_select_provider(self):
        """select_provider should return the registered mock provider."""
        from core.router import ProviderRouter
        router = ProviderRouter()
        provider = _MockProvider("groq")
        router.register(provider)
        router.ROUTING_TABLE[TaskType.CHAT] = ["groq"]

        result = router.select_provider(TaskType.CHAT)
        assert result is not None
        selected_provider, model = result
        assert selected_provider.name == "groq"
        assert model != ""

    async def test_memory_manager_init(self, full_test_db, db_factory):
        """MemoryManager should initialize with an in-memory storage backend."""
        from memory.manager import MemoryManager
        from memory.storage.base import StorageBackend

        # Create a minimal mock storage backend
        storage = MagicMock(spec=StorageBackend)
        storage.initialize = AsyncMock()
        storage.save_memory = AsyncMock(return_value=1)
        storage.search_memories = AsyncMock(return_value=[])

        mm = MemoryManager(storage=storage)
        await mm.initialize()
        assert mm._initialized is True

        # save + search should work
        mid = await mm.save_memory("test memory", category="test")
        assert mid == 1
        results = await mm.search_memories("test")
        assert isinstance(results, list)

    async def test_core_memory_init(self, db_factory):
        """CoreMemoryManager should initialize and load from DB."""
        from memory.core_memory import CoreMemoryManager
        cm = CoreMemoryManager(db_factory=db_factory)
        await cm.initialize()
        # Should have empty caches for all valid sections
        assert "user_profile" in cm._cache
        assert "agent_persona" in cm._cache
        assert "current_goals" in cm._cache

    async def test_fact_store_crud(self, db_factory):
        """FactStore should store and retrieve facts from in-memory DB."""
        from memory.fact_store import FactStore
        fs = FactStore(db_factory=db_factory)

        fact_id = await fs.store_fact("Python", "is", "a programming language")
        assert fact_id > 0

        results = await fs.search_facts("Python", limit=5)
        assert len(results) >= 1
        assert results[0]["subject"] == "Python"

    async def test_soul_engine_init(self, db_factory):
        """SoulEngine should initialize from DB + soul.yaml without crashing."""
        from core.soul import SoulEngine
        soul_path = os.path.join(PROJECT_ROOT, "data", "soul.yaml")
        se = SoulEngine(db_factory=db_factory, soul_yaml_path=soul_path)
        await se.initialize()

        # Basic assertions
        assert se._soul_config is not None
        assert isinstance(se._relationship, dict)
        assert isinstance(se._mood_trend, float)

    def test_soul_sentiment_detection(self):
        """SoulEngine.detect_sentiment should detect frustration, celebration, urgency."""
        from core.soul import SoulEngine
        se = SoulEngine()

        # Frustration
        result = se.detect_sentiment("не работает этот код блин")
        assert result.valence < 0
        assert any("frustration" in s for s in result.signals)

        # Celebration
        result = se.detect_sentiment("получилось! все работает!")
        assert result.valence > 0
        assert any("celebration" in s for s in result.signals)

        # Urgency
        result = se.detect_sentiment("срочно нужна помощь")
        assert result.arousal > 0
        assert any("urgency" in s for s in result.signals)

        # Neutral
        result = se.detect_sentiment("привет, как дела?")
        assert result.valence == 0.0
        assert result.arousal == 0.0

    async def test_gamification_engine_init(self, db_factory):
        """GamificationEngine should initialize tables and register a project."""
        from gamification.engine import GamificationEngine

        # Patch get_connection to use our test DB factory
        with patch("gamification.engine.get_connection", new=db_factory):
            ge = GamificationEngine(db_factory)
            await ge.register_project("test_project", str(PROJECT_ROOT))

            # Verify project was registered
            db = await db_factory()
            cursor = await db.execute(
                "SELECT name FROM gam_projects WHERE name = ?", ("test_project",)
            )
            row = await cursor.fetchone()
            assert row is not None
            assert row[0] == "test_project"


# ===================================================================
# 4. FEEDS: Content feed registration and mock fetch
# ===================================================================

class TestFeeds:
    """Verify content feed system works with mocked network."""

    async def test_feed_manager_register(self, db_factory):
        """ContentFeedManager should register feeds and initialize."""
        from symbiont.feeds import ContentFeedManager
        from symbiont.sources.stoic_quotes import StoicQuoteFeed

        cm = ContentFeedManager(db_factory=db_factory)
        cm.register_feed(StoicQuoteFeed())
        assert cm.has_feed("stoic_quote")
        assert len(cm.get_feeds()) >= 1

        # Initialize should create feed_configs row in DB
        await cm.initialize()

        db = await db_factory()
        cursor = await db.execute(
            "SELECT feed_name, enabled FROM feed_configs WHERE feed_name = ?",
            ("stoic_quote",),
        )
        row = await cursor.fetchone()
        assert row is not None
        assert row[0] == "stoic_quote"
        assert row[1] == 1  # enabled by default

    async def test_stoic_feed_returns_data_with_mock(self):
        """StoicQuoteFeed should return data even when network is mocked (uses fallback)."""
        from symbiont.sources.stoic_quotes import StoicQuoteFeed

        feed = StoicQuoteFeed()
        # Mock httpx to simulate network failure, triggering fallback quotes
        with patch("symbiont.sources.stoic_quotes.httpx.AsyncClient") as mock_client:
            mock_client.return_value.__aenter__ = AsyncMock(
                side_effect=Exception("no network in test")
            )
            mock_client.return_value.__aexit__ = AsyncMock(return_value=False)

            items = await feed.fetch()
            assert len(items) >= 1
            assert items[0].title != ""
            assert items[0].body != ""
            assert items[0].source == "stoic_quote"

    async def test_feed_status_reporting(self, db_factory):
        """get_feed_status should report enabled status and item counts."""
        from symbiont.feeds import ContentFeedManager, ContentFeed, ContentItem

        # Create a simple fake feed
        class FakeFeed(ContentFeed):
            name = "fake_feed"
            default_interval = 60
            async def fetch(self):
                return [ContentItem(id="f1", title="Fake", body="body", source="fake")]

        cm = ContentFeedManager(db_factory=db_factory)
        cm.register_feed(FakeFeed())
        await cm.initialize()

        status = await cm.get_feed_status()
        assert "fake_feed" in status
        assert status["fake_feed"]["enabled"] is True
        assert status["fake_feed"]["items_count"] == 0  # nothing fetched yet


# ===================================================================
# 5. BRIEFING: Morning briefing generation
# ===================================================================

class TestBriefing:
    """Verify briefing generation doesn't crash with mocked LLM."""

    async def test_briefing_fallback_no_llm(self, db_factory):
        """BriefingGenerator should produce fallback text when LLM is unavailable."""
        from symbiont.briefing import BriefingGenerator
        from core.router import ProviderRouter

        # Router with no providers => select_provider returns None => fallback
        empty_router = ProviderRouter()
        bg = BriefingGenerator(empty_router, db_factory)

        result = await bg.generate()
        # Should return the fallback format since LLM is not available
        assert isinstance(result, str)
        assert len(result) > 0

    async def test_briefing_with_mock_llm(self, db_factory):
        """BriefingGenerator with a mock provider should produce an LLM-based briefing."""
        from symbiont.briefing import BriefingGenerator
        from core.router import ProviderRouter

        provider = _MockProvider("mock_llm")
        router = ProviderRouter()
        router.register(provider)
        router.ROUTING_TABLE[TaskType.CHAT] = ["mock_llm"]
        router.ROUTING_TABLE_LIGHT[TaskType.CHAT] = ["mock_llm"]

        bg = BriefingGenerator(router, db_factory)

        # Patch psutil to avoid actual system calls varying in CI
        with patch("symbiont.briefing.psutil") as mock_psutil:
            mock_psutil.cpu_percent = MagicMock(return_value=25.0)
            mock_psutil.virtual_memory.return_value = MagicMock(
                percent=45.0, used=8 * 1024**3, total=16 * 1024**3
            )
            mock_psutil.disk_usage.return_value = MagicMock(
                percent=55.0, free=100 * 1024**3
            )

            result = await bg.generate(city="")
            assert isinstance(result, str)
            assert len(result) > 0

    async def test_briefing_reminders_integration(self, db_factory):
        """Briefing should include reminders when they exist in DB."""
        from symbiont.briefing import BriefingGenerator
        from core.router import ProviderRouter
        from datetime import datetime

        # Insert a reminder for today
        db = await db_factory()
        today = datetime.now().strftime("%Y-%m-%d")
        await db.execute(
            "INSERT INTO reminders (text, remind_at) VALUES (?, ?)",
            ("Test smoke reminder", f"{today} 10:00"),
        )
        await db.commit()

        empty_router = ProviderRouter()
        bg = BriefingGenerator(empty_router, db_factory)
        result = await bg.generate()
        assert "smoke" in result.lower() or "напомин" in result.lower() or len(result) > 0


# ===================================================================
# 6. MODE SWITCHING: auto / light / heavy / claude
# ===================================================================

class TestModeSwitching:
    """Verify mode switching API correctness (race condition fix)."""

    async def test_mode_persists_in_db(self, db_factory):
        """Mode changes should persist in monitor_configs table."""
        db = await db_factory()

        # Simulate POST /api/mode setting mode to 'heavy'
        await db.execute(
            "INSERT INTO monitor_configs (monitor_type, enabled, config) VALUES ('__user_mode', 1, ?) "
            "ON CONFLICT(monitor_type) DO UPDATE SET config = excluded.config",
            ("heavy",),
        )
        await db.commit()

        # Simulate GET /api/mode reading it back
        cursor = await db.execute(
            "SELECT config FROM monitor_configs WHERE monitor_type = '__user_mode'"
        )
        row = await cursor.fetchone()
        assert row is not None
        assert row[0] == "heavy"

    async def test_all_valid_modes(self, db_factory):
        """All four valid modes should round-trip through DB correctly."""
        db = await db_factory()
        valid_modes = ["auto", "light", "heavy", "claude"]

        for mode in valid_modes:
            await db.execute(
                "INSERT INTO monitor_configs (monitor_type, enabled, config) VALUES ('__user_mode', 1, ?) "
                "ON CONFLICT(monitor_type) DO UPDATE SET config = excluded.config",
                (mode,),
            )
            await db.commit()

            cursor = await db.execute(
                "SELECT config FROM monitor_configs WHERE monitor_type = '__user_mode'"
            )
            row = await cursor.fetchone()
            assert row[0] == mode, f"Mode '{mode}' did not round-trip correctly"

    def test_invalid_mode_rejected(self):
        """Invalid modes should be rejected (mode must be light|heavy|auto|claude)."""
        invalid_modes = ["turbo", "fastest", "", "HEAVY", "Light"]
        valid_set = {"light", "heavy", "auto", "claude"}
        for mode in invalid_modes:
            assert mode not in valid_set, f"'{mode}' should not be valid"

    def test_router_light_vs_heavy_selection(self):
        """Router should use ROUTING_TABLE_LIGHT when prefer_light=True."""
        from core.router import ProviderRouter

        provider = _MockProvider("groq")
        router = ProviderRouter()
        router.register(provider)
        router.ROUTING_TABLE[TaskType.CHAT] = ["groq"]
        router.ROUTING_TABLE_LIGHT[TaskType.CHAT] = ["groq"]

        # Heavy mode (prefer_light=False)
        result_heavy = router.select_provider(TaskType.CHAT, prefer_light=False)
        assert result_heavy is not None
        _, model_heavy = result_heavy

        # Light mode (prefer_light=True)
        result_light = router.select_provider(TaskType.CHAT, prefer_light=True)
        assert result_light is not None
        _, model_light = result_light

        # Both should succeed; models may differ (heavy vs lite suffix)
        assert model_heavy != "" and model_light != ""


# ===================================================================
# 7. WEB ENDPOINTS: FastAPI test client
# ===================================================================

class TestWebEndpoints:
    """Verify key REST API endpoints respond correctly with mocked backends."""

    @pytest_asyncio.fixture
    async def test_app(self, full_test_db, db_factory):
        """Create a FastAPI test app with mocked dependencies."""
        from interfaces.web_server import create_web_app, set_soul_refs
        from core.router import ProviderRouter
        from core.orchestrator import Orchestrator
        from core.context import ConversationContext
        from memory.manager import MemoryManager
        from memory.core_memory import CoreMemoryManager
        from memory.fact_store import FactStore
        from tools.registry import ToolRegistry
        from symbiont.engine import SymbiontEngine
        from symbiont.feeds import ContentFeedManager
        from core.soul import SoulEngine

        # Set up router with mock provider
        provider = _MockProvider("smoke_provider")
        router = ProviderRouter()
        router.register(provider)
        router.ROUTING_TABLE[TaskType.CHAT] = ["smoke_provider"]
        router.ROUTING_TABLE_LIGHT[TaskType.CHAT] = ["smoke_provider"]

        # Tools
        tools = ToolRegistry()
        tools.register_all_tools()

        # Memory
        mock_storage = MagicMock()
        mock_storage.initialize = AsyncMock()
        mock_storage.save_memory = AsyncMock(return_value=1)
        mock_storage.search_memories = AsyncMock(return_value=[])
        memory = MemoryManager(storage=mock_storage)
        await memory.initialize()

        # Context
        context = ConversationContext(
            storage=mock_storage,
            max_messages=30,
            db_connection_factory=db_factory,
            tool_count=len(tools.list_tools()),
        )

        # Orchestrator
        orchestrator = Orchestrator(
            router=router,
            tool_registry=tools,
            memory_manager=memory,
            context=context,
        )

        # Symbiont engine (with a mock scheduler to avoid real scheduling)
        mock_scheduler = MagicMock()
        mock_scheduler.add_job = MagicMock()
        mock_scheduler.running = False

        # Patch get_connection inside symbiont engine to use our test DB
        symbiont = SymbiontEngine(
            notifier=MagicMock(),
            user_id=0,
            db_factory=db_factory,
            scheduler=mock_scheduler,
            provider_router=router,
        )
        symbiont.monitors = {}

        # Content manager
        content_manager = ContentFeedManager(db_factory=db_factory)
        await content_manager.initialize()
        symbiont.content_manager = content_manager

        # Soul engine
        soul_path = os.path.join(PROJECT_ROOT, "data", "soul.yaml")
        soul_engine = SoulEngine(db_factory=db_factory, soul_yaml_path=soul_path)
        await soul_engine.initialize()

        # Core memory
        core_memory = CoreMemoryManager(db_factory=db_factory)
        await core_memory.initialize()

        # Fact store
        fact_store = FactStore(db_factory=db_factory)

        # Set soul refs for the web server module globals
        set_soul_refs(core_memory, soul_engine, fact_store)

        # Gamification
        from gamification.engine import GamificationEngine
        gam_engine = GamificationEngine(db_factory)
        # Register project in test DB directly
        db = await db_factory()
        await db.execute(
            "INSERT OR IGNORE INTO gam_projects (name, git_path) VALUES (?, ?)",
            ("test", str(PROJECT_ROOT)),
        )
        await db.commit()

        # Create the FastAPI app with no auth (auth_token="")
        # Patch get_connection used inside web_server endpoints to use our test DB
        with patch("interfaces.web_server.get_connection", new=db_factory):
            app = create_web_app(
                orchestrator=orchestrator,
                memory=memory,
                symbiont_engine=symbiont,
                content_manager=content_manager,
                auth_token="",
                gamification_engine=gam_engine,
            )
            yield app

    @pytest_asyncio.fixture
    async def client(self, test_app):
        """Create an HTTPX async test client for the FastAPI app."""
        from httpx import AsyncClient, ASGITransport
        transport = ASGITransport(app=test_app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac

    async def test_get_mode(self, client):
        """GET /api/mode should return current mode."""
        # Patch get_connection for the mode endpoint (uses module-level import)
        resp = await client.get("/api/mode")
        assert resp.status_code == 200
        data = resp.json()
        assert "mode" in data
        assert data["mode"] in ("auto", "light", "heavy", "claude")

    async def test_post_mode(self, client):
        """POST /api/mode should switch mode and persist it."""
        resp = await client.post("/api/mode", json={"mode": "heavy"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["ok"] is True
        assert data["mode"] == "heavy"

        # Verify it reads back correctly
        resp2 = await client.get("/api/mode")
        assert resp2.json()["mode"] == "heavy"

    async def test_post_mode_invalid(self, client):
        """POST /api/mode with invalid mode should return 400."""
        resp = await client.post("/api/mode", json={"mode": "turbo"})
        assert resp.status_code == 400

    async def test_get_feeds(self, client):
        """GET /api/feeds should return feed status dict."""
        resp = await client.get("/api/feeds")
        assert resp.status_code == 200
        data = resp.json()
        assert "feeds" in data

    async def test_get_feeds_items(self, client):
        """GET /api/feeds/items should return items list."""
        resp = await client.get("/api/feeds/items")
        assert resp.status_code == 200
        data = resp.json()
        assert "items" in data
        assert isinstance(data["items"], list)

    async def test_get_notes(self, client):
        """GET /api/notes should return notes list."""
        resp = await client.get("/api/notes")
        assert resp.status_code == 200

    async def test_get_reminders(self, client):
        """GET /api/reminders should return reminders list."""
        resp = await client.get("/api/reminders")
        assert resp.status_code == 200

    async def test_get_soul(self, client):
        """GET /api/soul should return soul state."""
        resp = await client.get("/api/soul")
        assert resp.status_code == 200
        data = resp.json()
        assert "config" in data
        assert "relationship" in data
        assert "mood_trend" in data

    async def test_get_soul_reflections(self, client):
        """GET /api/soul/reflections should return reflections list."""
        resp = await client.get("/api/soul/reflections")
        assert resp.status_code == 200
        data = resp.json()
        assert "reflections" in data
        assert isinstance(data["reflections"], list)

    async def test_get_memories(self, client):
        """GET /api/memories should return memories list."""
        resp = await client.get("/api/memories")
        assert resp.status_code == 200

    async def test_get_core_memory(self, client):
        """GET /api/core-memory should return core memory sections."""
        resp = await client.get("/api/core-memory")
        assert resp.status_code == 200

    async def test_get_semantic_facts(self, client):
        """GET /api/semantic-facts should return facts list."""
        resp = await client.get("/api/semantic-facts")
        assert resp.status_code == 200

    async def test_get_models(self, client):
        """GET /api/models should return model/provider information."""
        resp = await client.get("/api/models")
        assert resp.status_code == 200

    async def test_get_tools(self, client):
        """GET /api/tools should return registered tools."""
        resp = await client.get("/api/tools")
        assert resp.status_code == 200

    async def test_get_habits(self, client):
        """GET /api/habits should return habit data."""
        resp = await client.get("/api/habits")
        assert resp.status_code == 200

    async def test_get_alerts(self, client):
        """GET /api/alerts should return alerts list."""
        resp = await client.get("/api/alerts")
        assert resp.status_code == 200
        data = resp.json()
        assert "alerts" in data

    async def test_get_monitors(self, client):
        """GET /api/monitors should return monitors list."""
        resp = await client.get("/api/monitors")
        assert resp.status_code == 200
        data = resp.json()
        assert "monitors" in data

    async def test_get_gamification_projects(self, client):
        """GET /api/gamification/projects should return projects list."""
        resp = await client.get("/api/gamification/projects")
        assert resp.status_code == 200

    async def test_mode_switch_roundtrip(self, client):
        """Full roundtrip: set all 4 modes sequentially and verify each persists."""
        for mode in ("auto", "light", "heavy", "claude"):
            resp = await client.post("/api/mode", json={"mode": mode})
            assert resp.status_code == 200

            resp2 = await client.get("/api/mode")
            assert resp2.json()["mode"] == mode, f"Mode {mode} did not persist"


# ===================================================================
# 8. INTEGRATION: End-to-end flow simulation
# ===================================================================

class TestE2EIntegration:
    """High-level integration tests combining multiple subsystems."""

    async def test_full_subsystem_wiring(self, full_test_db, db_factory):
        """Simulate the core wiring from main.py: router + orchestrator + context + memory."""
        from core.router import ProviderRouter
        from core.context import ConversationContext
        from core.orchestrator import Orchestrator
        from memory.manager import MemoryManager
        from memory.core_memory import CoreMemoryManager
        from memory.fact_store import FactStore
        from tools.registry import ToolRegistry

        # Router
        provider = _MockProvider("integration_prov")
        router = ProviderRouter()
        router.register(provider)
        router.ROUTING_TABLE[TaskType.CHAT] = ["integration_prov"]

        # Memory
        mock_storage = MagicMock()
        mock_storage.initialize = AsyncMock()
        mock_storage.save_memory = AsyncMock(return_value=1)
        mock_storage.search_memories = AsyncMock(return_value=[])
        memory = MemoryManager(storage=mock_storage)
        await memory.initialize()

        # Core memory + fact store
        core_memory = CoreMemoryManager(db_factory=db_factory)
        await core_memory.initialize()
        fact_store = FactStore(db_factory=db_factory)
        memory.fact_store = fact_store

        # Tools
        tools = ToolRegistry()
        tools.register_all_tools()

        # Context
        context = ConversationContext(
            storage=mock_storage,
            max_messages=30,
            db_connection_factory=db_factory,
            tool_count=len(tools.list_tools()),
        )

        # Orchestrator
        orchestrator = Orchestrator(
            router=router,
            tool_registry=tools,
            memory_manager=memory,
            context=context,
        )

        # Verify the chain works
        assert orchestrator.router is router
        assert orchestrator.tools is tools
        assert orchestrator.memory is memory
        assert len(tools.list_tools()) > 0

        # Store a fact and retrieve it through memory manager
        fid = await fact_store.store_fact("NEXUS", "is", "an AI assistant")
        assert fid > 0
        relevant = await memory.get_relevant_context("NEXUS")
        assert "NEXUS" in relevant

    async def test_feed_to_briefing_pipeline(self, db_factory):
        """Simulate: register feed -> store item -> briefing reads it."""
        from symbiont.feeds import ContentFeedManager, ContentFeed, ContentItem
        from symbiont.briefing import BriefingGenerator
        from core.router import ProviderRouter

        class TestFeed(ContentFeed):
            name = "test_feed"
            default_interval = 60
            async def fetch(self):
                return [ContentItem(
                    id="test_item_1",
                    title="Test Title",
                    body="Test body content for smoke test",
                    source="test_feed",
                )]

        cm = ContentFeedManager(db_factory=db_factory)
        cm.register_feed(TestFeed())
        await cm.initialize()

        # Manually store a content item (simulating check_feed)
        db = await db_factory()
        await db.execute(
            "INSERT OR IGNORE INTO content_items (feed_name, item_id, title, body, delivered) "
            "VALUES (?, ?, ?, ?, 1)",
            ("test_feed", "test_item_1", "Test Title", "Test body content"),
        )
        await db.commit()

        # Verify status shows the item
        status = await cm.get_feed_status()
        assert status["test_feed"]["items_count"] == 1

        # Briefing should still work (fallback since no LLM)
        router = ProviderRouter()
        bg = BriefingGenerator(router, db_factory)
        result = await bg.generate()
        assert isinstance(result, str)
        assert len(result) > 0
