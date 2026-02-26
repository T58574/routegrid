# NEXUS — Claude Code Instructions

## Project
Personal Jarvis-style AI assistant. **Web UI** is the primary interface (FastAPI + Vanilla JS SPA). Telegram bot is alert-only (startup briefing + mood check). ReAct agent loop, multi-provider LLM routing, PC control, memory, notes/reminders, scheduler, and symbiont system (background monitoring, habit learning, proactive briefings). NotificationService sends to both WebSocket clients and Telegram.

## Stack
- Python 3.12+, aiogram 3.x, FastAPI, asyncio throughout
- Package manager: pip, run with `python main.py`

## Project Structure

```
NEXUS/
├── main.py                     # Entry point — initializes all components, wires them together
├── config.py                   # Pydantic settings, reads from .env
├── .env                        # API keys (not in git)
│
├── core/
│   ├── orchestrator.py         # ReAct agent loop: LLM → tool calls → LLM → response (streaming)
│   ├── router.py               # Provider selection by TaskType, cooldown/rate-limit, quota-aware
│   └── context.py              # Conversation history + system prompt + notes/reminders/habits injection
│
├── providers/                  # All LLM providers implement BaseProvider
│   ├── base.py                 # BaseProvider ABC, Message/CompletionResult dataclasses, TaskType enum
│   ├── openai_provider.py      # GenericOpenAIProvider — unified class for all OpenAI-compatible providers
│   ├── anthropic_provider.py   # Anthropic Claude: native Messages API, streaming, tools, vision
│   ├── gemini_provider.py      # Gemini: Google SDK (not OpenAI-compatible), config-driven chains
│   ├── quirks.py               # Provider-specific hooks: TPM retry, tool_use_failed, quota tracking
│   └── loader.py               # YAML config parser + provider factory (reads data/models.yaml)
│
├── tools/                      # LLM-callable tools — smart filtering by keywords
│   ├── registry.py             # ToolRegistry: register, keyword-activated groups, _strip_defaults()
│   ├── pc_control.py           # open/close app, type_text, press_key, media, screenshot, clipboard, shell
│   ├── file_management.py      # create/delete/rename/copy files and folders
│   ├── window_management.py    # list/focus/minimize/maximize/close/move windows
│   ├── volume_control.py       # set/get volume, mute
│   ├── git_tools.py            # git operations with read-only/write permission system
│   ├── shell.py                # CMD execution, dangerous command detection
│   ├── web_search.py           # DuckDuckGo search (DDGS)
│   ├── web_reader.py           # Webpage text extraction (trafilatura)
│   ├── code_exec.py            # Sandboxed Python execution
│   ├── system_info.py          # CPU/RAM/disk/processes via psutil
│   ├── weather.py              # Open-Meteo API: current weather + 3-day forecast, geocoding
│   ├── news.py                 # Google News RSS
│   ├── currency.py             # CoinGecko crypto + fiat rates
│   ├── notes.py                # CRUD notes/todos (SQLite)
│   ├── reminders.py            # Reminders: one-time + cron, notify/execute (SQLite)
│   ├── app_database.py         # App registry: JSON + Windows Registry scan, fuzzy match
│   ├── symbiont_tools.py       # manage_monitor, get_my_habits, set_briefing_preference
│   └── feed_tools.py           # manage_feed, check_feed_now (content feed management)
│
├── audio/
│   ├── stt.py                  # SpeechToText: Groq Whisper (whisper-large-v3-turbo)
│   └── tts.py                  # TextToSpeech: edge-tts, auto-lang detect, +20% speed
│
├── memory/
│   ├── db.py                   # SQLite + FTS5 + WAL. Tables: memories, conversations, notes, reminders, user_patterns, monitor_configs, monitor_alerts
│   ├── manager.py              # MemoryManager: facade over StorageBackend
│   ├── summarizer.py           # LLM context summarization (>30 msgs), fallback to trim
│   └── storage/
│       ├── base.py             # StorageBackend ABC
│       ├── sqlite_backend.py   # Local SQLite storage
│       ├── supabase_backend.py # Cloud Supabase storage (PostgreSQL)
│       └── schema.sql          # Supabase SQL schema
│
├── interfaces/
│   ├── notifier.py             # NotificationService: WebSocket + Telegram unified notifications
│   ├── telegram_bot.py         # aiogram bot — alert-only (startup briefing + mood check)
│   └── web_server.py           # FastAPI + WebSocket chat + REST API (20+ endpoints)
│
├── utils/
│   ├── formatting.py           # md_to_telegram_html(), strip_for_tts()
│   └── translator.py           # RU→EN translation for LLM input token optimization
│
├── symbiont/                   # Proactive AI behavior — background monitoring, habit learning
│   ├── engine.py               # SymbiontEngine: coordinator for monitors, habits, alerts, content feeds
│   ├── monitors.py             # SystemMonitor, CryptoMonitor, NewsMonitor (background checks)
│   ├── habits.py               # HabitTracker: user pattern learning (time/topic/tool)
│   ├── briefing.py             # BriefingGenerator: LLM-powered morning digest (weather+tasks+crypto+APOD+chess+stoic)
│   ├── feeds.py                # ContentFeed ABC, ContentItem, ContentFeedManager (instant delivery)
│   └── sources/                # Content feed sources — each implements ContentFeed
│       ├── nasa_apod.py        # NASA Astronomy Picture of the Day (24h)
│       ├── lichess_puzzle.py   # Lichess daily chess puzzle (24h)
│       ├── stoic_quotes.py     # Stoic quotes API + fallback (24h)
│       ├── reddit_feed.py      # Reddit hot posts, configurable subreddits (4h)
│       ├── hackernews_feed.py  # Hacker News AI/ML keyword filter (2h)
│       └── rss_feed.py         # Generic RSS: Google News, Naked Science, arXiv, E1.ru
│
├── scheduler/
│   └── jobs.py                 # APScheduler: health 30m, briefing 09:00, habits 1h, monitors, 9 feeds, mood 21:00
│
├── web/                        # Static frontend (served by FastAPI)
│   ├── index.html              # SPA shell with sidebar navigation
│   ├── css/
│   │   └── style.css           # Dark theme, adaptive layout
│   └── js/
│       ├── api.js              # WebSocket/REST client, auth
│       ├── app.js              # SPA routing, navigation, init
│       ├── chat.js             # Chat: WebSocket streaming, bubbles, tool status
│       └── dashboard.js        # Dashboard: status, notes, feeds, symbiont
│
├── data/
│   ├── models.yaml             # Model/provider config (models, chains, limits, routing)
│   ├── apps.json               # Static app database
│   └── nexus.db                # SQLite database
│
└── devlog/                     # Development logs (see devlog/CLAUDE.md)
    ├── CLAUDE.md               # Devlog structure guide
    ├── session-NN-*.md          # Per-session logs
    └── status.md               # Current project status snapshot
```

## Key Rules

### Providers — Config-Driven
- **All models/chains/limits/routing defined in `data/models.yaml`** — never hardcode in Python
- `providers/loader.py` reads YAML, creates provider instances via factory
- `GenericOpenAIProvider` handles all OpenAI-compatible providers (Groq, Cerebras, OpenRouter, any new)
- `AnthropicProvider` uses native Anthropic Messages API (not OpenAI-compatible), converts messages/tools format
- `GeminiProvider` stays custom (Google SDK), but chains from YAML
- Routing: configurable per-TaskType (see `routing:` section in models.yaml), tier-aware (max_tier constraint on re-route)
- `model_metadata` section: per-model tier (1-3), context_window, capabilities list
- On 429: 60s model cooldown + auto-rotation within chain, then failover to next provider, last-resort ignores cooldowns
- Quota-aware: >70% → prefer light models, >90% → deprioritize
- **Adding a new model**: edit `data/models.yaml` (models section + model_metadata), restart bot
- **Adding a new OpenAI-compatible provider**: add section in `data/models.yaml`, zero Python code
- Provider-specific behavior via quirks system (`providers/quirks.py`)

### Quirks (provider-specific hooks)
- `tool_use_failed_retry` — Groq: retry without tools or with heavy model
- `tpm_short_retry` — Groq: parse "try again in Xms", short sleep + retry
- `daily_request_tracker` — auto-injected when `limits.daily_requests` present
- `daily_token_tracker` — auto-injected when `limits.daily_tokens` present
- `tpm_tracker` — auto-injected when `limits.tpm` present

### Tools
- Tool schemas must NOT contain `"default"` fields — breaks Groq and Gemini
- `_strip_defaults()` in registry.py handles this automatically
- All tool functions are async, return str
- Smart filtering: 18 core tools always sent, rest keyword-activated by user message
- Tool groups: files, windows, volume, pc_control, shell, git, media, apps, symbiont

### OpenRouter specifics
- Requires "Enable free endpoints that may publish prompts" in account privacy settings
- Venice provider excluded via `extra_body` in models.yaml

### Telegram bot (alert-only)
- **All interactive UI migrated to Web UI.** Bot is now alert-only.
- `start_bot()` receives all components injected from main.py — does NOT create them internally
- Remaining features: startup briefing (system stats + Web UI link), mood check (21:00 inline buttons 1-5)
- Auth: `_is_authorized(user_id)` on mood callback
- `notifier` param — NotificationService instance created in main.py, bot wired via `set_bot()`

### NotificationService
- `interfaces/notifier.py` — sends to all WebSocket clients AND Telegram
- Created in main.py, passed to SymbiontEngine, ContentFeedManager, scheduler, reminders, web_server
- WebSocket connections registered/unregistered by ws_chat handler
- Telegram bot ref set in start_bot() after Bot instance created
- Methods: `send(text, parse_mode)`, `send_web_only(text)`, `register_ws()`, `unregister_ws()`

### Web Interface (primary UI)
- `web_server.py` is a thin layer — all logic in orchestrator/memory/symbiont, never duplicate
- WebSocket `/ws/chat` uses `orchestrator.process_message_stream()` with streaming chunks
- 20+ REST endpoints: status, notes CRUD, reminders CRUD, feeds, monitors, models, apps, memory, mood, TTS, image analysis, voice STT
- Auth optional: `WEB_AUTH_TOKEN` in .env, if empty = no auth (binds 127.0.0.1 only)
- CSP header middleware: `default-src 'self'; script-src 'self' https://cdn.jsdelivr.net; ...`
- Frontend: Vanilla JS (no frameworks), IIFE modules on `window.NexusChat` / `NexusDashboard` / `NexusAPI` / `NexusApp`
- Markdown rendering via marked.js + DOMPurify (both CDN) — all marked.parse() wrapped in DOMPurify.sanitize()
- 8 SPA sections: chat, status, notes, feeds, symbiont, memory, apps, models
- Notification toasts: wired via WebSocket `notification` message type → toast container + inline chat display
- Tool status labels in `chat.js` — TOOL_STATUS dict maps tool names to Russian UI labels
- Static files served from `web/` directory via FastAPI StaticFiles mount
- `create_web_app()` receives: orchestrator, memory, symbiont_engine, content_manager, stt, tts, app_db, auth_token, notifier

### Content Feeds (content delivery platform)
- `ContentFeedManager` coordinates all feeds — created in main.py, bot/user_id set in start_bot()
- `ContentFeed` ABC: each source implements `fetch() -> list[ContentItem]`
- 9 feeds: NASA APOD, Lichess puzzle, Stoic quote, Reddit, Hacker News, 5x RSS
- **Zero token cost** in normal prompts — feeds run via scheduler → send directly to Telegram, bypassing LLM
- LLM used only for briefing (1x/day) and stoic quote interpretation
- Dedup via `content_items` table (`UNIQUE(feed_name, item_id)`, INSERT OR IGNORE)
- Config in `feed_configs` table, live-updatable via `/feeds` or `manage_feed` tool
- Adding a new feed: create class in `symbiont/sources/`, register in main.py, zero other changes needed
- `get_feeds()` / `has_feed()` — public accessors, never access `_feeds` directly from outside

### Symbiont (proactive behavior)
- `SymbiontEngine` is the coordinator — created in main.py, bot ref set in start_bot()
- 3 monitors run on APScheduler intervals: system (30m), crypto (15m), news (60m)
- Alerts deduplicated via `monitor_alerts` table (2h window)
- `HabitTracker` runs on every user message (fire-and-forget asyncio.create_task)
- Patterns: time_activity, topic_frequency, tool_usage — confidence threshold 0.7
- `BriefingGenerator` produces LLM-powered morning digest, fallback to raw format
- Confirmed habits injected into system prompt via `_habits_context` in context.py
- Config in `monitor_configs` table (SQLite), live-updatable via `manage_monitor` tool
- All monitors gracefully handle errors (log + skip, never crash)

### Context & Summarization
- Tool results truncated at context layer: `MAX_TOOL_RESULT_LENGTH = 2000` chars
- `maybe_summarize()` triggers on message count (>30) OR token estimate (>12K)
- Hybrid approach: Phase 1 masks old tool results (>200 chars, older than last 10 msgs) → Phase 2 LLM summarization only if still over threshold
- `task_brief` injected in system prompt on model rotation — preserves task context across providers
- `task_brief` cleared on cancel, normal completion, and max-rounds fallback

### Token Optimization
- System prompt, tool results, orchestrator messages — all in English (Cyrillic tokenizes 2-3x worse)
- `utils/translator.py`: translates Russian user input → English before LLM context (uses `deep-translator`, free Google Translate)
- Original Russian kept for: skill matching, memory queries, task type detection, tool keyword matching
- Translated English used for: LLM context storage (system prompt + user messages + tool results)
- Telegram UI (`_TOOL_STATUS`, buttons) stays Russian — not sent to LLM
- Tool return strings must always be English — they persist in LLM context

### Orchestrator concurrency
- `asyncio.Lock` serializes all LLM processing (single-user bot)
- Lock acquired via `asyncio.wait_for(timeout=120)` — prevents deadlock
- Gemini retry capped at 5s (longer delays → model cooldown + router handles it)
- `cb_retry` callback acquires lock before mutating context

## DevLog — ОБЯЗАТЕЛЬНО

**После КАЖДОЙ сессии разработки** необходимо обновить девлоги:

1. **Создать файл сессии** в `devlog/session-NN-<описание>.md` по шаблону из `devlog/CLAUDE.md`
2. **Обновить `devlog/status.md`** — актуальный снапшот проекта (компоненты, TODO)
3. **Обновить `devlog/CLAUDE.md`** — добавить новый файл в список
4. **Обновить этот CLAUDE.md** — если изменилась структура проекта или ключевые правила

Что записывать:
- FEAT: новая функциональность (файл, что делает)
- FIX: баг и как починен
- REFACTOR: что изменено и зачем
- Новые/изменённые файлы
- Новые env-переменные

**НЕ пропускать.** Без логов теряется контекст между сессиями.

## Environment Variables
```
TELEGRAM_BOT_TOKEN       — bot token from @BotFather
TELEGRAM_USER_ID         — your Telegram user ID (only this ID can use the bot)
ANTHROPIC_API_KEY        — setup-token (claude setup-token) or API key from console.anthropic.com
GROQ_API_KEY             — groq.com (free, no card)
GEMINI_API_KEY           — aistudio.google.com (free)
CEREBRAS_API_KEY         — cloud.cerebras.ai (free)
OPENROUTER_API_KEY       — openrouter.ai (free, enable "publish prompts" in privacy)
ELEVENLABS_API_KEY       — optional, 10K chars/month free
TTS_VOICE_RU             — ru-RU-SvetlanaNeural (default)
TTS_VOICE_EN             — en-US-AriaNeural (default)
TTS_RATE                 — +20% (default)
VOICE_RESPONSES          — false (default)
SUPABASE_URL             — cloud storage URL (optional, empty = SQLite)
SUPABASE_KEY             — cloud storage service key (optional)
STORAGE_BACKEND          — auto/supabase/sqlite (default: auto)
CONTEXT_MAX_MESSAGES     — summarize threshold (default: 30)
SUMMARY_BATCH_SIZE       — messages per summarization (default: 20)
DEFAULT_CITY             — city for weather briefing (optional)
NASA_API_KEY             — api.nasa.gov (free, register for own key)
REDDIT_SUBREDDITS        — comma-separated subreddit names (default: programming,technology,pathofexile,MachineLearning,selfhosted)
HN_KEYWORDS              — comma-separated HN filter keywords (default: LLM,AI,GPT,Claude,Machine Learning,Neural)
ARXIV_CATEGORIES         — comma-separated arXiv categories (default: cs.AI,cs.CL)
MOOD_CHECK_TIME          — evening mood check time HH:MM (default: 21:00)
WEB_PORT                 — web server port (default: 8765)
WEB_AUTH_TOKEN           — web auth token (default: empty = no auth)
```
