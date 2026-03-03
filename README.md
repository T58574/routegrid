# NEXUS

Personal AI assistant with Web UI, multi-provider LLM routing, PC control, and proactive behavior system.

## What it does

- **ReAct agent loop** — LLM thinks, calls tools, observes results, responds
- **Multi-provider routing** — Anthropic, Gemini, Groq, Cerebras, OpenRouter with automatic failover and rate-limit handling
- **30+ tools** — PC control, file management, shell, web search, weather, crypto, notes, reminders, and more
- **Web UI** — real-time chat via WebSocket, dashboard with notes/feeds/monitors
- **Symbiont** — background monitoring (system, crypto, news), habit learning, morning briefings
- **Content feeds** — NASA APOD, Lichess puzzles, Stoic quotes, Reddit, Hacker News, RSS
- **Memory** — SQLite with FTS5, conversation summarization, user pattern tracking
- **Telegram bot** — alert-only (startup briefing + mood check)

## Quick start

```bash
# Clone
git clone https://github.com/your-username/NEXUS.git
cd NEXUS

# Install dependencies
pip install -r requirements.txt

# Configure
cp .env.example .env
# Edit .env with your API keys

# Run
python main.py
```

Web UI opens at `http://localhost:8765`

## Team Collaboration (Owner Approval)

After clone, each collaborator should run:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/setup-collab.ps1
```

Then use:

```bash
git checkout -b feat/some-change
git submit
# or direct verified push of current branch
git ship
```

`git submit` creates/updates a Pull Request and requests owner review automatically.
`git ship` runs quick checks, commits local changes (if needed), and pushes current branch directly.

In Web UI chat there is also a button `Проверить и запушить` that runs the same verified check/commit/push flow and returns a short report.

## Requirements

- Python 3.12+
- Windows (PC control tools use pyautogui/mss)
- At least one LLM API key (Groq is free and recommended to start)

## Configuration

All model/provider config is in `data/models.yaml` — add new models or providers without touching Python code.

See `.env.example` for all available environment variables.

## Architecture

```
main.py                  → Entry point, wires everything together
core/orchestrator.py     → ReAct agent loop (LLM ↔ tools)
core/router.py           → Provider selection, failover, rate limits
providers/               → LLM providers (config-driven from models.yaml)
tools/                   → 30+ LLM-callable tools
interfaces/web_server.py → FastAPI + WebSocket + REST API
interfaces/telegram_bot.py → Alert-only Telegram bot
symbiont/                → Background monitoring, habits, briefings
memory/                  → SQLite storage, summarization
web/                     → Vanilla JS SPA frontend
```

## License

MIT
