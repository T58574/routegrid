# NEXUS — Project Knowledge

## Identity
- **Name**: NEXUS — personal AI agent (Jarvis-style)
- **Interface**: Web UI (primary), Telegram (alerts only)
- **Root**: C:\Users\zalupix\Documents\VibeProjecting\NEXUS

## Directory Map
- `main.py` — entry point, wires all components
- `config.py` — Pydantic settings from .env
- `core/` — orchestrator (ReAct loop), planner, router, context, subagent, skills
- `providers/` — LLM providers (GenericOpenAI, Anthropic, Gemini), quirks, loader
- `tools/` — LLM-callable tools: file_management, web_search, shell, notes, reminders, pc_control, etc.
- `audio/` — STT (Groq Whisper), TTS (edge-tts + ElevenLabs)
- `memory/` — SQLite + FTS5, summarizer, sessions, timeline, budget, graph_builder
- `interfaces/` — web_server (FastAPI + WS), notifier, telegram_bot
- `symbiont/` — background engine: monitors, habits, briefing, feeds (9 sources)
- `scheduler/` — APScheduler jobs
- `web/` — static frontend (Vanilla JS SPA): index.html, css/, js/
- `data/` — models.yaml (LLM config), apps.json, nexus.db
- `mcp_client/` — MCP protocol client for external tool servers
- `cli/` — Rich TUI, startup display, setup commands
- `utils/` — translator (RU→EN for token optimization)

## Key Patterns

### Adding a Tool
1. Create async function in `tools/` module, return str
2. Add to `get_tool_definitions()` — no "default" fields in schema (breaks Groq/Gemini)
3. Add tool name to group in `tools/registry.py` (`_TOOL_GROUPS`)
4. Tool auto-registers on startup via `register_all_tools()`

### Adding a Provider
- OpenAI-compatible: add API key to .env + section in `data/models.yaml`. Zero Python.
- Native: create class in `providers/`, extend BaseProvider

### Code Editing Flow
- `list_project` — explore structure (depth 1-4, excludes __pycache__/.git/etc)
- `read_file` — read any file with line numbers (blocks .env/keys)
- `edit_file` — find-and-replace (exact match, must match once). Works in project dir + safe dirs.

## Rules
- All tool functions: async, return English str
- No "default" in tool parameter schemas
- System prompt + tool results in English (token optimization)
- User-facing text in Russian
- On 429: 60s cooldown → chain rotation → failover
- Dangerous actions: confirm first (delete, shell, git push)
