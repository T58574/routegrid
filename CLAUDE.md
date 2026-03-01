# NEXUS — Claude Code Instructions

## Project
Personal Jarvis-style AI assistant. **Web UI** is the primary interface (FastAPI + Vanilla JS SPA). Telegram bot is alert-only (startup briefing + mood check). ReAct agent loop, multi-provider LLM routing, PC control, memory, notes/reminders, scheduler, and symbiont system (background monitoring, habit learning, proactive briefings).

## Stack
- Python 3.12+, aiogram 3.x, FastAPI, asyncio throughout
- Package manager: pip, run with `python main.py`

## Git
- **Single branch: `main`** — no feature branches, no branching workflow
- Commit and push directly to main
- Never create feature/fix/dev branches

## Structure (top-level)
- `main.py` — entry point, wires all components
- `config.py` — Pydantic settings from `.env`
- `core/` — orchestrator (ReAct loop), planner (multi-step), router (provider selection), context (history + system prompt)
- `providers/` — BaseProvider ABC, GenericOpenAIProvider (all OpenAI-compatible), AnthropicProvider, GeminiProvider, quirks, loader
- `tools/` — 37 LLM-callable tools (+ MCP external), group-based filtering, registry
- `audio/` — STT (Groq Whisper), TTS (edge-tts + ElevenLabs)
- `memory/` — SQLite + FTS5 memory store, **singleton connection pool** (`_PooledConnection`), non-destructive summarizer, TTL/LFU eviction, fact store, `graph_builder.py` (knowledge graph link analysis)
- `interfaces/` — notifier (WebSocket + Telegram), telegram_bot (alert-only), web_server (FastAPI + WS + REST)
- `symbiont/` — engine, monitors (system/crypto/news), habits, briefing, feeds (9 content sources in `sources/`)
- `scheduler/` — APScheduler jobs
- `web/` — static frontend (Vanilla JS SPA, dark theme)
- `data/` — `models.yaml` (LLM config), `apps.json`, `nexus.db`
- `mcp_client/` — MCP client — connects to external MCP servers, auto-discovers tools
- `gamification/` — project progress tracking: git-based XP, 15 levels, 14 achievements, streaks, auto-scan scheduler
- `mcp_factory/` — MCP server factory — scaffold, deploy, remove custom MCP servers; `mcp_servers/` stores generated code
- `cli/` — Rich-based CLI output, startup display, setup commands
- `devlog/` — session logs, status snapshot
- `.claude/` — hooks, agents, commands, scripts (Claude Code ecosystem config)

## Key Rules

### Providers — Config-Driven
- **All models/chains/limits/routing in `data/models.yaml`** — never hardcode in Python
- `GenericOpenAIProvider` handles all OpenAI-compatible providers (Groq, Cerebras, OpenRouter, etc.)
- `AnthropicProvider` — native Messages API (not OpenAI-compatible)
- `GeminiProvider` — Google SDK (not OpenAI-compatible)
- **Adding a model**: edit `models.yaml` (models + model_metadata sections), restart
- **Adding an OpenAI-compatible provider**: add key to `.env` + section in `models.yaml`, zero Python code
- On 429: 60s cooldown + chain rotation → failover → last-resort ignores cooldowns
- Quirks system (`providers/quirks.py`): provider-specific hooks (TPM retry, tool_use_failed, quota tracking)

### Tools
- Tool schemas must NOT contain `"default"` fields — breaks Groq/Gemini. `_strip_defaults()` handles this.
- All tool functions are async, return str (English — persists in LLM context)
- Group-based filtering: 6 core tools always sent (web_search, execute_shell, read_file, fetch_webpage, notes, reminders), 6 optional groups toggled via Web UI
- Groups: info (weather/currency/news), files, windows, pc, symbiont, feeds
- Volume/media controls are UI-only (REST endpoints in web_server.py, not LLM tools)

### MCP Servers — External Tools
- Config: `data/mcp_servers.yaml` — add servers, restart. Zero Python code.
- Each server = tool group `mcp_{name}`, toggleable in Web UI
- Security: only connect servers you trust — they have same access as native tools
- Tool results prefixed with `[MCP:source]` to prevent prompt injection
- Max 50 tools per server, server name validation (`^[a-z0-9_-]+$`), HTTPS warnings

### Token Optimization
- System prompt, tool results, orchestrator messages — all in English (Cyrillic tokenizes 2-3x worse)
- `utils/translator.py`: RU user input → EN before LLM context (free Google Translate)
- Original Russian kept for: skill matching, memory queries, task type detection
- UI strings (Telegram, Web) stay Russian — not sent to LLM

### Orchestrator
- `asyncio.Lock` serializes LLM processing (single-user). Lock timeout 120s.
- Multi-step planning: `AgentPlanner` detects complexity → LLM generates 2-5 step plan → injected into system prompt
- **Parallel sub-agents**: `should_parallelize()` detects independent sub-tasks (conjunction + action verbs) → `create_parallel_plan()` → `SubAgentCoordinator` runs them via `asyncio.gather()` → `ResultAggregator` synthesizes response
- Sub-agent = minimal agent loop (`core/subagent.py`): own messages, shared router + tools, Semaphore(3) on LLM calls, max 5 rounds, 120s timeout
- Parallel branch runs ONLY when sequential plan not created; falls back to sequential on any failure
- Self-correction: `_check_tool_errors()` after tool batch → correction hints. Budget: 3/session, 2 retries/tool.
- Context: `maybe_summarize()` on >30 msgs or >12K tokens. Hybrid: observation masking → LLM summarization.
- `task_brief` injected on model rotation — preserves context across providers

### Web Interface
- `web_server.py` is a thin layer — all logic in orchestrator/memory/symbiont, never duplicate
- WebSocket `/ws/chat` with streaming. 20+ REST endpoints.
- Frontend: Vanilla JS, IIFE modules (`NexusChat`/`NexusDashboard`/`NexusAPI`/`NexusApp`)
- Markdown: marked.js + DOMPurify (both CDN). All `marked.parse()` wrapped in `DOMPurify.sanitize()`
- Auth optional: `WEB_AUTH_TOKEN` in .env, empty = no auth

### Telegram — Alert-Only
- All interactive UI in Web UI. Bot: startup briefing + mood check (21:00).
- `start_bot()` receives all components from main.py

### NotificationService
- `interfaces/notifier.py` — sends to WebSocket clients AND Telegram
- Created in main.py, passed to symbiont/scheduler/reminders/web_server

### Content Feeds & Symbiont
- 9 feeds (NASA, Lichess, Stoic, Reddit, HN, 5x RSS) — scheduler-driven, zero LLM cost in normal operation
- Dedup via `content_items` table. Config in `feed_configs` table (live-updatable).
- Adding a feed: create class in `symbiont/sources/`, register in main.py
- 3 monitors (system/crypto/news), alerts deduped 2h. HabitTracker on every message.
- BriefingGenerator: LLM morning digest (weather+tasks+crypto+APOD+chess+stoic)

### CLI
- `cli/setup.py` — command router. Adding command: add to `COMMANDS` dict, implement function.
- `python main.py setup anthropic` for API key setup

### Claude Code Ecosystem (`.claude/`)
- **Hooks** (`settings.json`): SessionStart (load status.md), Stop (Telegram notify + devlog reminder), PostToolUse Edit|Write (syntax check + ruff format), PreToolUse Bash (LLM gate for destructive cmds)
- **Hook scripts** (`hooks/`): `check_syntax.py`, `notify_telegram.py`, `ruff_format.py`
- **Agents** (`agents/`): `reviewer.md` (read-only, sonnet — security/quality/conventions), `explorer.md` (read-only, haiku — fast navigation), `debugger.md` (full tools, sonnet — REPRODUCE→DIAGNOSE→FIX→VERIFY)
- **Commands** (`commands/`): `verify.md` — 5-phase quality gate (syntax → imports → lint → diff review → summary)
- **MCP servers** (`data/mcp_servers.yaml`): 5 servers — filesystem, context7, server-github (disabled), server-memory, sequential-thinking (disabled)

## DevLog — ОБЯЗАТЕЛЬНО

**После КАЖДОЙ сессии** обновить:
1. Создать `devlog/session-NN-<описание>.md` по шаблону из `devlog/CLAUDE.md`
2. Обновить `devlog/status.md` — актуальный снапшот
3. Обновить `devlog/CLAUDE.md` — добавить файл в список
4. Обновить этот CLAUDE.md — если изменилась структура/правила

Записывать: FEAT/FIX/REFACTOR + файлы + env-переменные.

## Environment
See `.env.example` for API keys and `config.py` for all settings with defaults.
