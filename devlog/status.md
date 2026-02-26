# NEXUS — Текущий статус

**Обновлено:** 2026-02-26

## Общее

Персональный Jarvis-ассистент. Telegram-бот + **Web UI** с ReAct агентом, multi-provider LLM, управление Windows ПК, память, планировщик, **симбионт-система** (фоновый мониторинг, обучение привычкам, проактивные брифинги) и **контент-платформа** (9 фидов, enhanced briefing, mood tracking).

## Архитектура

```
Web UI → WebSocket ──────→ Orchestrator (ReAct loop) → Provider Router → LLM
Telegram → Alert-only             ↕                            ↕
                            Tool Registry              4 Providers
                            (50+ tools)          (Groq/Gemini/Cerebras/OR)
                                  ↕
                        Context Manager ← Memory (SQLite)
                                       ← Summarizer
                                       ← Notes/Reminders injection
                                       ← Habits injection (symbiont)
                                  ↕
                        NotificationService ← WebSocket + Telegram
                                  ↕
                        SymbiontEngine ← Monitors (system/crypto/news)
                                      ← HabitTracker
                                      ← BriefingGenerator (LLM-powered, enhanced)
                                      ← ContentFeedManager (9 feeds → NotificationService)
```

## Компоненты — статус

| Компонент | Статус | Детали |
|-----------|--------|--------|
| ReAct Orchestrator | ✅ Готов | 10 итераций, streaming, cancel, auto-continue, tool try/except, partial results, task_brief on rotation, lock timeout (120s) |
| Provider Router | ✅ Готов | Config-driven, tier-aware routing, TPM-aware, cooldowns, last-resort pass |
| Model Config | ✅ Готов | `data/models.yaml` — модели, цепочки, лимиты, quirks, model_metadata (tier/ctx_window/capabilities) |
| GenericOpenAIProvider | ✅ Готов | Единый класс для Groq/Cerebras/OpenRouter, quirks-система |
| Gemini | ✅ Готов | 2.0-flash + flash-lite, streaming, config-driven chains, retry cap 5s |
| Cerebras | ✅ Готов | gpt-oss-120b + qwen-3-235b + llama3.1-8b, **text-only** (supports_tools=False) |
| Tool Registry | ✅ Готов | Smart filtering + compact mode, 10 keyword groups (incl. feeds) |
| PC Control (14 tools) | ✅ Готов | apps, keyboard, screenshot, clipboard, media, shell |
| File Management (7) | ✅ Готов | CRUD файлов и папок |
| Window Management (6) | ✅ Готов | focus, minimize, maximize, move, resize |
| Volume Control (3) | ✅ Готов | set/get volume, mute |
| Git Tools | ✅ Готов | read-only + write с подтверждением |
| Shell Execution | ✅ Готов | CMD, детекция опасных команд |
| Web Search | ✅ Готов | DuckDuckGo (ddgs) |
| Web Reader | ✅ Готов | trafilatura extraction |
| Weather | ✅ Готов | Open-Meteo API, геокодинг, WMO-описание, UV, ветер, облачность, восход/закат |
| News | ✅ Готов | Google News RSS |
| Currency | ✅ Готов | CoinGecko, 17 крипто + фиат |
| Code Execution | ✅ Готов | Sandboxed Python |
| System Info | ✅ Готов | psutil |
| Notes | ✅ Готов | CRUD, SQLite |
| Reminders | ✅ Готов | one-time + cron, notify/execute |
| App Database | ✅ Готов | JSON + Registry scan, fuzzy match |
| **SymbiontEngine** | ✅ Готов | Координатор мониторов, привычек, алертов, контент-фидов. Dedup 2ч. |
| **SystemMonitor** | ✅ Готов | CPU >80% sustained, RAM >85%, Disk >90%, top CPU process |
| **CryptoMonitor** | ✅ Готов | BTC/ETH, CoinGecko API, порог >5% |
| **NewsMonitor** | ✅ Готов | DuckDuckGo по ключевым словам, URL dedup |
| **HabitTracker** | ✅ Готов | time/topic/tool паттерны, confidence scoring, decay |
| **BriefingGenerator** | ✅ Готов | LLM-powered утренний дайджест (погода+задачи+крипта+система+APOD+шахматы+стоики) |
| **ContentFeedManager** | ✅ Готов | 9 фидов, scheduler-driven, instant delivery, dedup via DB |
| **NasaApodFeed** | ✅ Готов | NASA APOD API, 24h interval |
| **LichessPuzzleFeed** | ✅ Готов | Lichess daily puzzle, 24h |
| **StoicQuoteFeed** | ✅ Готов | stoic-quotes.com + 10 fallback quotes, 24h |
| **RedditFeed** | ✅ Готов | r/programming, r/technology, r/pathofexile, r/MachineLearning, r/selfhosted, 4h |
| **HackerNewsFeed** | ✅ Готов | AI/ML keywords, Algolia API, 2h |
| **RSSFeed (5 instances)** | ✅ Готов | Google News (2h), Naked Science (6h), arXiv AI/CL (12h), E1.ru Ekb (4h) |
| **Feed Tools (2)** | ✅ Готов | manage_feed, check_feed_now |
| **Mood Tracking** | ✅ Готов | Вечерний чекап 21:00, inline buttons (1-5), mood_log |
| **Symbiont Tools (3)** | ✅ Готов | manage_monitor, get_my_habits, set_briefing_preference |
| Memory (SQLite) | ✅ Готов | FTS5, WAL mode |
| Context Summarizer | ✅ Готов | Hybrid: observation masking + LLM summarization, token-aware trigger (12K), tool result truncation (2K) |
| STT | ✅ Готов | Groq Whisper |
| TTS | ✅ Готов | edge-tts, auto-lang, +20% speed |
| Telegram Bot | ✅ Alert-only | Startup briefing + mood check (21:00). Все команды/UI мигрированы в Web UI |
| **NotificationService** | ✅ Готов | Единая абстракция: WebSocket + Telegram, используется symbiont/scheduler/reminders/feeds |
| **Web UI** | ✅ Готов | FastAPI + Vanilla JS SPA, WebSocket чат, 8 разделов (chat/status/notes/feeds/symbiont/memory/apps/models), CRUD notes/reminders, image upload, TTS, notification toasts, DOMPurify, CSP, sessionStorage auth |
| Scheduler | ✅ Готов | health 30m, briefing 09:00, habits 1h, monitors, 9 feed jobs, mood 21:00 |

## Статистика

- **Python-файлов:** ~45
- **Зарегистрированных тулов:** 50+
- **LLM моделей:** 11 через 4 провайдера
- **Telegram:** alert-only (startup + mood check)
- **Web REST endpoints:** 20+
- **SQLite таблиц:** 12 (memories, conversations, notes, reminders, memories_fts, user_patterns, monitor_configs, monitor_alerts, feed_configs, content_items, mood_log)
- **ENV переменных:** 21
- **Фоновых мониторов:** 3 (system, crypto, news)
- **Контент-фидов:** 9 (NASA, Lichess, Stoic, Reddit, HN, 5x RSS)

## TODO

### Высокий приоритет
- [x] ~~Tier-aware model routing~~ → model_tiers в YAML, max_tier в routing
- [x] ~~Summarizer не запускался~~ → добавлен вызов maybe_summarize() в orchestrator
- [x] ~~Tool execution crashes ReAct loop~~ → try/except обёртка
- [x] ~~Skills false positives~~ → pattern anchoring + length gate
- [x] ~~Provider exhaustion drops partial work~~ → last-resort pass + partial results
- [x] ~~Quirks hardcoded TaskType.CHAT~~ → uses _last_task_type
- [x] ~~Phase 3 Symbiont~~ → engine + 3 монитора + habits + briefing + 3 тула
- [x] ~~Phase 4 Content Platform~~ → ContentFeedManager + 9 фидов + enhanced briefing + mood tracking
- [x] ~~Web UI security review~~ → XSS (DOMPurify+CSP), token→sessionStorage, input validation, monitor status from DB
- [x] ~~Web UI polish (Session 20)~~ → CSP img-src https: (external images), NewsMonitor persistence, new backend endpoints, dashboard UI
- [ ] Протестировать end-to-end (запуск, фиды, брифинг с новыми секциями, mood check)
- [x] ~~Зарегать NASA API key на api.nasa.gov~~
- [x] ~~pip install feedparser httpx~~
- [x] ~~Streaming для handle_voice и handle_photo~~ → мигрировано в Web UI (image upload + TTS)
- [x] ~~Миграция Telegram → Web UI~~ → telegram_bot.py stripped to alert-only, все функции в Web UI

### Средний приоритет
- [x] ~~Model capability metadata~~ → model_metadata в YAML
- [x] ~~Manual mode switch~~ → Light/Heavy/Auto кнопки
- [x] ~~Context compression~~ → tool result truncation + token-aware summarization
- [x] ~~Task continuity token~~ → task_brief on rotation
- [x] ~~NewsMonitor: персистить _seen_urls между рестартами~~ → lazy load из monitor_alerts при первом check()
- [ ] HabitTracker: расширить suggest_automation() за пределы morning_crypto
- [ ] Исследовать лучшие edge-tts голоса
- [ ] SSML для более естественной речи
- [ ] ElevenLabs интеграция

### Низкий приоритет / идеи
- [ ] `openai_provider.py`: "rate" in error_str false-positive detection
- [ ] `router.py`: Last-resort doesn't check has_tpm_budget
- [ ] `sqlite_backend.py`: Connection churn (3 new connections per turn)
- [ ] Dual SQLite paths (db.py with lock vs sqlite_backend.py without)
- [ ] Плагинная система для тулов
- [x] ~~Веб-интерфейс (помимо Telegram)~~ → FastAPI + Vanilla JS, WebSocket chat, dashboard
- [ ] Мультиязычный системный промпт
- [ ] Web UI: cancel во время стриминга (concurrent WebSocket reader task)
- [ ] Web UI: deduplicate voice recording logic (app.js + chat.js → shared helper)
- [ ] Web UI: dead CSS cleanup (.progress-fill.green, .text-green)
- [ ] Web UI: mood check UI (сейчас только через Telegram inline buttons)
- [ ] Steam price monitor (отложено)
- [ ] LLM-powered content ranking по привычкам
- [ ] Smart delivery timing по паттернам активности
