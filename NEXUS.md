NEXUS — Agent AI. Python 3.12 / FastAPI / asyncio / SQLite WAL+FTS5 / Vanilla JS SPA.
Run: python main.py → localhost:8765 | Test: python -m pytest tests/ -v

CRITICAL RULES
  DB: memory.db.get_connection() only — never sqlite3.connect() directly
  BG tasks: safe_bg() from utils/async_utils — never ensure_future
  Models: data/models.yaml only — never hardcode IDs or pricing
  Frontend: marked.parse() → DOMPurify.sanitize() always
  web_server.py thin — logic in orchestrator/memory
  Tool fns: async, return str English, no default fields in schemas
  No new dependencies without approval

SINGLETONS: app.state.orchestrator / .router / .hook_manager / .smart_router / .multi_orchestrator

LANGUAGE: code/tools/logs English | UI text Russian

REFERENCE: NEXUS.md (arch) FRONTEND.md (web/) CLAUDE.md (hooks/git) .env.example config.py
