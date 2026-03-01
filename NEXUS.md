# NEXUS — Project Knowledge

## Identity
- **Name**: NEXUS — personal AI agent (Jarvis-style)
- **Interface**: Web UI (primary), Telegram (alerts only)
- **Root**: C:\Users\zalupix\Documents\VibeProjecting\NEXUS
- **Stack**: Python 3.12, FastAPI, asyncio, SQLite + FTS5

## Directory Map
- `main.py` — entry point, wires all components
- `config.py` — Pydantic settings from .env
- `core/` — orchestrator (ReAct loop), planner (multi-step), router (provider selection), context, subagent
- `providers/` — LLM providers: GenericOpenAI (Groq, Cerebras, OpenRouter, etc.), Anthropic, Gemini. Config in `data/models.yaml`
- `tools/` — 37+ LLM-callable tools (+ MCP external), group-based filtering, registry
- `audio/` — STT (Groq Whisper), TTS (edge-tts + ElevenLabs)
- `memory/` — SQLite + FTS5, summarizer, storage backends, graph_builder
- `interfaces/` — web_server (FastAPI + WS), notifier (WebSocket + Telegram), telegram_bot
- `symbiont/` — background engine: 3 monitors (system/crypto/news), habits, briefing, 9 feeds
- `scheduler/` — APScheduler jobs
- `web/` — static frontend (Vanilla JS SPA, dark theme)
- `data/` — `models.yaml` (LLM config), `apps.json`, `nexus.db`
- `mcp_client/` — MCP protocol client, auto-discovers external tools
- `mcp_factory/` — scaffold, deploy, remove custom MCP servers
- `utils/` — translator (RU->EN for token optimization)

## Architecture

### Orchestrator (core/orchestrator.py)
- ReAct agent loop: think -> act -> observe -> repeat
- Multi-step planning: AgentPlanner detects complex queries -> generates 2-5 step plan
- Parallel sub-agents: independent sub-tasks run via asyncio.gather(), Semaphore(3)
- Self-correction: checks tool errors, injects hints. Budget: 3/session, 2 retries/tool
- Context summarization on >30 msgs or >12K tokens

### Router (core/router.py)
- Provider selection based on models.yaml chains
- On 429: 60s cooldown -> chain rotation -> failover -> last-resort
- task_brief injected on model rotation to preserve context

### Tools
- 6 core tools always available: web_search, execute_shell, read_file, fetch_webpage, notes, reminders
- 6 optional groups toggled via Web UI: info, files, windows, pc, symbiont, feeds
- Code tools: edit_file (find-and-replace), list_project (directory tree), verify_code, run_pipeline
- MCP tools: external servers from `data/mcp_servers.yaml`, each = toggleable group `mcp_{name}`
- All tool functions: async, return English str
- Tool schemas must NOT contain "default" fields (breaks Groq/Gemini)
- Dangerous actions (delete/format/shutdown/registry/kill): UI shows confirm buttons

### Code Editing Flow
1. `list_project` — explore structure (depth 1-4, excludes __pycache__/.git)
2. `read_file` — read file with line numbers (blocks .env/keys)
3. `edit_file` — exact find-and-replace (must match once, 5-30 lines)

### Symbiont
- 3 monitors: system (CPU/RAM/disk), crypto (BTC/ETH prices), news (RSS)
- HabitTracker: learns user patterns from every message
- BriefingGenerator: LLM morning digest (weather+tasks+crypto+APOD+chess+stoic)
- 9 content feeds: NASA APOD, Lichess puzzle, Stoic quote, Reddit, HN, 5x RSS
- Alerts deduped 2h. Feed dedup via content_items table

## Rules
- System prompt, tool results, orchestrator messages — English (token optimization)
- User-facing responses — Russian
- Dangerous actions: confirm=true parameter, UI renders buttons. Never ask in text.
- No speculation about file contents — use read_file
- No partial answers — finish what you started
- Tools first, talk after. One-line report after each tool
