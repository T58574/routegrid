"""Seed data — hardcoded improvement plans inserted on first run."""

import logging

from memory.db import get_connection

logger = logging.getLogger(__name__)

_SEED_IMPROVEMENTS = [
    (
        "core",
        "Multi-user support",
        "Replace asyncio.Lock single-user model with per-session contexts and isolated conversation histories",
        "medium",
        "high",
        "feature",
    ),
    (
        "core",
        "Persistent sub-agent results",
        "Cache parallel sub-agent results in memory so follow-up questions can reuse them without re-running",
        "low",
        "medium",
        "optimization",
    ),
    (
        "core",
        "Self-correction budget per task",
        "Reset correction budget per conversation turn instead of per session to allow more recovery in long sessions",
        "medium",
        "low",
        "fix",
    ),
    (
        "providers",
        "Streaming tool calls",
        "Support streaming responses even when tool use is active — currently switches to non-streaming on tool-bearing turns",
        "medium",
        "high",
        "feature",
    ),
    (
        "providers",
        "Cost tracking per provider",
        "Track estimated token cost per provider and expose in /api/models — useful for quota-aware routing",
        "low",
        "medium",
        "feature",
    ),
    (
        "providers",
        "Provider health dashboard",
        "Expose real-time latency and error rate metrics per provider for smarter routing decisions",
        "low",
        "medium",
        "feature",
    ),
    (
        "tools",
        "Tool result caching",
        "Cache read-only tool results (file reads, system info) for a short TTL to reduce redundant I/O in multi-step plans",
        "low",
        "low",
        "optimization",
    ),
    (
        "tools",
        "Tool usage analytics",
        "Track which tools are used most/least per session and expose via API for UI display",
        "low",
        "low",
        "feature",
    ),
    (
        "tools",
        "Test coverage for tools",
        "Add unit tests for core tools — notes, reminders, file management. Currently zero test coverage.",
        "high",
        "medium",
        "quality",
    ),
    (
        "audio",
        "Wake word detection",
        "Add always-on wake word (e.g. 'Hey NEXUS') using a local lightweight model like openWakeWord",
        "medium",
        "high",
        "feature",
    ),
    (
        "audio",
        "Streaming TTS playback",
        "Stream TTS audio as it's generated rather than waiting for full synthesis — reduces perceived latency",
        "medium",
        "medium",
        "optimization",
    ),
    (
        "audio",
        "Voice activity detection",
        "Add VAD to auto-stop recording on silence instead of requiring manual stop",
        "medium",
        "medium",
        "feature",
    ),
    (
        "memory",
        "Vector embeddings",
        "Add optional embedding-based semantic search alongside FTS5 for better fuzzy recall of related memories",
        "medium",
        "high",
        "feature",
    ),
    (
        "memory",
        "Memory decay / aging",
        "Implement confidence decay over time for memories not reinforced — prevents stale facts from dominating context",
        "low",
        "medium",
        "feature",
    ),
    (
        "memory",
        "Memory categories UI",
        "Expose memory categories in Web UI with filtering and bulk delete by category",
        "low",
        "low",
        "ux",
    ),
    (
        "interfaces",
        "REST API versioning",
        "Add /api/v1/ prefix with backward-compatible versioning before the API surface grows further",
        "low",
        "low",
        "architecture",
    ),
    (
        "interfaces",
        "WebSocket reconnection",
        "Frontend should auto-reconnect on WS disconnect with exponential backoff",
        "medium",
        "low",
        "fix",
    ),
    (
        "interfaces",
        "API rate limiting",
        "Add per-IP rate limiting on expensive endpoints (/api/chat/image) to prevent abuse",
        "medium",
        "low",
        "security",
    ),
    (
        "scheduler",
        "Job history / audit log",
        "Persist scheduler job execution history with outcomes to SQLite for debugging missed jobs",
        "low",
        "low",
        "observability",
    ),
    (
        "scheduler",
        "Dynamic job scheduling via chat",
        "Allow scheduling recurring jobs via natural language in chat",
        "medium",
        "medium",
        "feature",
    ),
    (
        "mcp_client",
        "MCP server health checks",
        "Ping MCP servers periodically and auto-disable unreachable ones to avoid tool call failures",
        "medium",
        "low",
        "reliability",
    ),
    (
        "mcp_client",
        "Tool result sandboxing",
        "Run MCP tool results through stricter prompt injection filtering beyond current prefix tagging",
        "high",
        "medium",
        "security",
    ),
    (
        "mcp_client",
        "MCP server discovery",
        "Support automatic discovery of local MCP servers via a well-known registry or local socket",
        "low",
        "high",
        "feature",
    ),
    (
        "web",
        "Mobile responsive layout",
        "Web UI is desktop-only — add responsive breakpoints for tablet/phone use",
        "medium",
        "medium",
        "ux",
    ),
    (
        "web",
        "Conversation export",
        "Allow exporting chat history as Markdown or JSON from the UI",
        "low",
        "low",
        "feature",
    ),
    (
        "web",
        "Keyboard shortcuts",
        "Add keyboard shortcuts for common actions: new chat, toggle voice, submit message",
        "low",
        "low",
        "ux",
    ),
    (
        "cli",
        "Interactive config wizard",
        "Replace manual .env editing with an interactive TUI wizard for first-time setup",
        "medium",
        "medium",
        "ux",
    ),
    (
        "cli",
        "Health check command",
        "Add 'python main.py check' that validates all API keys, DB integrity, and dependency availability",
        "medium",
        "low",
        "devex",
    ),
    (
        "data",
        "Config hot-reload",
        "Watch models.yaml and mcp_servers.yaml for changes and reload without restart using watchdog",
        "medium",
        "medium",
        "devex",
    ),
    (
        "data",
        "DB migrations",
        "Add Alembic or simple versioned migration scripts instead of relying on CREATE TABLE IF NOT EXISTS everywhere",
        "high",
        "medium",
        "quality",
    ),
    (
        "data",
        "Config validation on startup",
        "Validate models.yaml schema on startup and surface errors clearly instead of cryptic runtime failures",
        "medium",
        "low",
        "quality",
    ),
    (
        "utils",
        "Translation caching",
        "Cache RU→EN translations for identical inputs to avoid redundant Google Translate API calls in repeated queries",
        "low",
        "low",
        "optimization",
    ),
    (
        "utils",
        "Offline translation fallback",
        "Fall back to a local model (e.g. argostranslate) when Google Translate is unavailable instead of passing raw Cyrillic to LLM",
        "medium",
        "medium",
        "reliability",
    ),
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
