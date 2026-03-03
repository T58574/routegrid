# NEXUS вЂ” Project Knowledge

## Identity
- **NEXUS** вЂ” personal AI agent (Jarvis-style), ReAct loop, multi-provider LLM routing
- **Stack**: Python 3.12+, FastAPI, asyncio, SQLite + FTS5, Vanilla JS SPA
- **Interface**: Web UI (primary, port 8765), Telegram (alerts only)
- **Run**: `python main.py` | **Config**: `config.py` (Pydantic from `.env`)

## Architecture
- `main.py` вЂ” entry, wires all components
- `core/` вЂ” orchestrator (ReAct), planner, router, context, subagent, soul, agentic_loop, completion_engine
- `providers/` вЂ” GenericOpenAI (Groq/Cerebras/OpenRouter/SambaNova/Cloudflare/Mistral), Anthropic, Gemini
- `tools/` вЂ” 37+ tools (+ MCP external), group-based filtering, registry
- `memory/` вЂ” SQLite+FTS5, singleton pool (`_PooledConnection`), summarizer, fact store, knowledge graph
- `interfaces/` вЂ” web_server (FastAPI+WS+52 REST endpoints), notifier (WS+Telegram), telegram_bot
- `symbiont/` вЂ” engine, 3 monitors (system/crypto/news), habits, briefing, 9 feeds in `sources/`
- `data/` вЂ” `models.yaml` (LLM config), `mcp_servers.yaml`, `soul.yaml`, `nexus.db`
- `mcp_client/` вЂ” MCP client, auto-discovers external tools
- `mcp_factory/` вЂ” scaffold/deploy/remove custom MCP servers via Web UI wizard
- `gamification/` вЂ” git XP + session achievements showcase (unlock events, progress summaries)
- `web/` вЂ” Vanilla JS SPA, dark glassmorphism theme, IIFE modules (20+ JS files)
- `cli/` вЂ” Rich CLI, startup display, setup commands
- `scheduler/` вЂ” APScheduler jobs
- `.github/` вЂ” PR checks CI, CODEOWNERS, PR template, auto-merge workflow
- `scripts/` вЂ” collaboration helpers (`setup-collab.ps1`, `submit-pr.ps1`, `check-and-push.ps1`)
- `.githooks/` вЂ” local git safety hooks (blocks direct push to main/master)

## Rules

### Providers вЂ” Config-Driven
- **All config in `data/models.yaml`** вЂ” never hardcode models/chains/limits in Python
- Adding model: edit `models.yaml` (models + model_metadata), restart
- Adding OpenAI-compatible provider: add key to `.env` + section in `models.yaml`, zero Python
- On 429: 60s cooldown в†’ chain rotation в†’ failover в†’ last-resort ignores cooldowns
- 3-level error classification: daily exhaustion / too large / temporary rate limit
- Quirks (`providers/quirks.py`): TPM retry, tool_use_failed, quota tracking

### Tools
- Async, return `str` (English). Schemas must NOT contain `"default"` (breaks Groq/Gemini)
- Core always: web_search, execute_shell, read_file, fetch_webpage, fetch_webpage_jina, notes, reminders
- 6 optional groups (Web UI toggle): info, files, windows, pc, symbiont, feeds
- MCP: `data/mcp_servers.yaml`, each = group `mcp_{name}`, results prefixed `[MCP:source]`
- Dangerous actions: confirm=true, UI renders buttons. Never ask in text.

### Token Optimization
- System/tool/orchestrator messages вЂ” English (Cyrillic tokenizes 2-3x worse)
- `utils/translator.py`: RU input в†’ EN before LLM. UI strings stay Russian.

### Orchestrator
- asyncio.Lock serializes (single-user), 120s timeout
- Multi-step: AgentPlanner в†’ 2-5 step plan. Parallel: SubAgentCoordinator via asyncio.gather()
- Sub-agent: own messages, shared router+tools, Semaphore(3), max 5 rounds, 120s timeout
- Self-correction: 3/session, 2 retries/tool. Context: summarize >30 msgs or >12K tokens.
- Multi-Orchestrator preflight sanitizes agent model/provider overrides before run and emits warnings.
- Model ID checks now cover `provider_api`, `claude_code_cli`, `codex_cli`, and `cursor_cli` (format + availability where possible).
- For large graphs (`>1` agent), heavy backends (`claude_code_cli`/`codex_cli`/`cursor_cli`) run a 1-agent smoke check per backend/model pair before full execution.
- Heavy-agent smoke failures now fail fast with deterministic diagnostics instead of waiting for full-graph timeouts.
- Backend-aware default timeouts: `provider_api=150s`, `claude_code_cli=180s`, `codex_cli=180s`, `cursor_cli=180s` (unless agent timeout explicitly set).
- Heavy backend prompts are compacted/staged when context becomes too large (reduces chunk/separator overflow failures).
- `codex_cli` compacts the **full** payload (`system_prompt + task prompt`) before CLI call using stricter backend-specific limits.
- Heavy-backend compaction also normalizes separators (wraps oversized single lines), and `codex_cli` injects explicit chunk boundaries to avoid `separator/chunk longer than limit` failures even below max chars.
- On heavy-backend `prompt_overflow` errors, orchestrator retries once with aggressive prompt compaction before failing the agent.
- If `codex_cli` still overflows after aggressive retry, orchestrator performs one emergency ultra-compact retry (head/tail context template) before returning failure.
- Per-agent timeout safety cap now applies during normalization: `provider_api<=300s`, `claude_code_cli<=240s`, `codex_cli<=180s`.
- If all agents fail, synthesis is skipped and a deterministic failure report is returned (no fabricated plan).
- Web Orchestrator UI shows 3 interactive "next-step commands" generated from final report text (failure/partial/success aware).
- Web Orchestrator history includes status filters (`all/completed/failed/cancelled/running`) for fast diagnostics lookup.
- Web Orchestrator has one-click `РђРІС‚Рѕ-РёСЃРїСЂР°РІР»РµРЅРёРµ` rerun that builds a remediation goal from the previous report.
- Orchestrator runs are persisted for all terminal outcomes (`completed`, `failed`, `cancelled`) with final diagnostic text for history restore.

### Code Editing
1. `list_project` вЂ” explore (depth 1-4, excludes __pycache__/.git)
2. `read_file` вЂ” read with line numbers (blocks .env/keys)
3. `edit_file` вЂ” exact find-and-replace (must match once, 5-30 lines)

## Stats (session 63, 2026-03-03)
- ~151 Python files | 37+ tools | ~43 models (9 providers) | 23 JS modules
- 37 SQLite tables | 152+ REST endpoints | 21 ENV vars | 9 feeds (6 sources)
- Memory: 3-layer (core + semantic + episodic) | Soul Engine | Gamification

---

## Extended Reference

> Below is detailed documentation for development tools (Claude Code, Codex, etc.).
> The NEXUS runtime uses only the section above (в‰¤4000 chars).

### Web Interface
- `web_server.py` вЂ” thin layer, all logic in orchestrator/memory/symbiont, never duplicate
- WebSocket `/ws/chat` with streaming. 52+ REST endpoints.
- Frontend: Vanilla JS, IIFE modules (NexusChat/NexusDashboard/NexusAPI/NexusApp)
- Markdown: marked.js + DOMPurify (CDN). Auth optional: `WEB_AUTH_TOKEN`
- 10+ sections: chat, dashboard, tools, models config, architecture, notes, reminders, sessions, gamification, soul

### Memory System (3-layer)
- **Core Memory** (`memory/core_memory.py`) вЂ” self-editable persistent facts, always in system prompt
- **Semantic Facts** (`memory/fact_store.py`) вЂ” LLM-extracted, searchable
- **Episodic** (`memory/db.py`) вЂ” conversations, sessions, timeline
- Singleton pool `_PooledConnection` in `memory/db.py`, all access via `get_connection()`
- Maintenance: TTL/LFU eviction, decay. Migrations: `memory/migrations.py`

### Soul Engine
- Personality/sentiment/relationship tracking (`core/soul.py`)
- Nightly self-reflection via LLM. Config: `data/soul.yaml`
- Personas: 4 modes (assistant, coder, analyst, creative)

### Symbiont
- 3 monitors: system (CPU/RAM/disk), crypto (BTC/ETH), news (RSS) вЂ” alerts deduped 2h
- HabitTracker: learns from every message
- BriefingGenerator: LLM morning digest (weather+tasks+crypto+APOD+chess+stoic)
- 9 feeds: NASA APOD, Lichess puzzle, Stoic quote, Reddit, HN, 5x RSS
- Adding feed: create class in `symbiont/sources/`, register in main.py

### Gamification
- Git-based XP tracking, 15 levels, 14 achievements, streaks
- Auto-scan scheduler. Engine: `gamification/engine.py`
- Session achievements (from `sessions/session_messages`): `gamification/session_achievements.py`
- API showcase endpoints: `/api/sessions/achievements/summary`, `/api/sessions/{id}/achievements`, `/api/sessions/achievements/history`, `/api/sessions/achievements/recompute`

### MCP Factory
- Scaffold, deploy, remove custom MCP servers via Web UI wizard
- AI code generation + validation pipeline + hot-deploy
- Generated servers in `mcp_servers/`

### Provider Details
- `GenericOpenAIProvider` вЂ” all OpenAI-compatible (Groq, Cerebras, OpenRouter, SambaNova, Cloudflare, Mistral)
- `AnthropicProvider` вЂ” native Messages API (not OpenAI-compatible)
- `GeminiProvider` вЂ” Google SDK (not OpenAI-compatible)
- Auto-disable provider 1h on daily limit, same-provider fallback guard
- `task_brief` injected on model rotation вЂ” preserves context across providers

### Telegram
- Alert-only: startup briefing + startup Web UI URL + mood check (21:00)
- `start_bot()` receives all components from main.py

### NotificationService
- `interfaces/notifier.py` вЂ” sends to WebSocket + Telegram
- Created in main.py, injected into symbiont/scheduler/reminders/web_server

### CLI
- `cli/setup.py` вЂ” command router. Adding: add to COMMANDS dict, implement function.
- `python main.py setup anthropic` for API key setup

### Environment
- See `.env.example` for API keys, `config.py` for all settings with defaults
- Web access: `WEB_PORT`, `WEB_AUTH_TOKEN`, optional `WEB_PUBLIC_HOST` for fixed LAN URL in startup alerts
- Key providers: Groq (primary, free), Gemini, Cerebras, OpenRouter, SambaNova, Cloudflare, Mistral
- TTS: edge-tts + ElevenLabs | STT: Groq Whisper + Speechmatics
- Content: NASA_API_KEY, REDDIT_SUBREDDITS, HN_KEYWORDS, ARXIV_CATEGORIES

### Collaboration (GitHub)
- PR-first workflow for team changes, protected `main`.
- CI checks in `.github/workflows/pr-checks.yml`.
- Optional label-driven auto-merge in `.github/workflows/auto-merge.yml`.
- CODEOWNERS at `.github/CODEOWNERS` for owner-gated approvals.
- Owner alert workflow in `.github/workflows/pr-owner-alert.yml`.
- One-time collaborator setup: `powershell -ExecutionPolicy Bypass -File scripts/setup-collab.ps1`.
- Direct verified push shortcut: `git ship` (`scripts/check-and-push.ps1`) or chat button `РџСЂРѕРІРµСЂРёС‚СЊ Рё Р·Р°РїСѓС€РёС‚СЊ`.

### Database (SQLite вЂ” data/nexus.db)
- Core: messages, notes, reminders, sessions, users
- Memory: memory_entries, memory_facts, timeline_events
- Content: content_items, feed_configs
- Monitoring: system_metrics, crypto_prices, news_items
- Tracking: xp_events, habit_entries, activity_log, session_achievement_unlocks, session_achievement_summary
- Config: core_memory, soul_state

### Active TODOs
**High**: End-to-end test | Web UI for Core Memory/Soul | CI stability (config defaults done)
**Medium**: MCP Factory pip auto-install | MCP Factory validation | Gamification in briefing
**Done recently**: CI fix (config.py defaults) | Branch cleanup | Orchestrator SVG telemetry | Session achievements
**Ideas**: Plugin system | Multilingual prompt | Steam monitor | LLM content ranking | Mood check UI


