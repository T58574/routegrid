# Session 14 — 2026-02-26 — Phase 4: Content Delivery Platform

## Что сделано

FEAT: `symbiont/feeds.py` — ContentFeed ABC + ContentItem dataclass + ContentFeedManager (register, initialize, check_feed, dedup, toggle, instant delivery to Telegram)
FEAT: `symbiont/sources/nasa_apod.py` — NasaApodFeed (NASA APOD API, 24h interval, requires NASA_API_KEY)
FEAT: `symbiont/sources/lichess_puzzle.py` — LichessPuzzleFeed (Lichess daily puzzle API, no auth)
FEAT: `symbiont/sources/stoic_quotes.py` — StoicQuoteFeed (stoic-quotes.com API + 10 hardcoded fallbacks)
FEAT: `symbiont/sources/reddit_feed.py` — RedditFeed (Reddit JSON API, hot posts, configurable subreddits, score > 10 filter)
FEAT: `symbiont/sources/hackernews_feed.py` — HackerNewsFeed (Algolia API, keyword search, points > 50)
FEAT: `symbiont/sources/rss_feed.py` — Generic RSSFeed class + 5 pre-configured feeds (Google News, Naked Science, arXiv AI/CL, E1.ru Ekb)
FEAT: `tools/feed_tools.py` — manage_feed + check_feed_now LLM tools
FEAT: `symbiont/briefing.py` — enhanced briefing with NASA APOD, Lichess puzzle, stoic quote sections
FEAT: `interfaces/telegram_bot.py` — /feeds command, feed toggle callbacks, mood check (1-5 inline buttons, 21:00 schedule)
FEAT: `scheduler/jobs.py` — feed check jobs (per-feed intervals), mood check cron job
FEAT: `memory/db.py` — 3 new tables: feed_configs, content_items, mood_log
FEAT: `config.py` — new env vars: nasa_api_key, reddit_subreddits, hn_keywords, arxiv_categories, mood_check_time
FEAT: `main.py` — ContentFeedManager wiring, all 9 feeds registered, passed to start_bot
FIX: QA fixes — cb_mood int() parse guard, stoic dedup includes date, mood_check_time validation, _feeds encapsulation (get_feeds/has_feed), extracted _render_feeds_message helper

## Новые файлы

- `symbiont/feeds.py`
- `symbiont/sources/__init__.py`
- `symbiont/sources/nasa_apod.py`
- `symbiont/sources/lichess_puzzle.py`
- `symbiont/sources/stoic_quotes.py`
- `symbiont/sources/reddit_feed.py`
- `symbiont/sources/hackernews_feed.py`
- `symbiont/sources/rss_feed.py`
- `tools/feed_tools.py`

## Изменённые файлы

- `memory/db.py` — 3 new tables
- `config.py` — 5 new env vars
- `symbiont/engine.py` — content_manager attribute
- `symbiont/briefing.py` — 3 new briefing sections + content_manager param
- `interfaces/telegram_bot.py` — /feeds, feed toggles, mood check, _render_feeds_message, _content_manager global
- `scheduler/jobs.py` — feed jobs, mood job, content_manager param
- `tools/registry.py` — feed_tools registration + "feeds" keyword group
- `main.py` — ContentFeedManager init + wiring

## Конфиг

Новые env-переменные:
```
NASA_API_KEY=             # api.nasa.gov (free, зарегать свой)
REDDIT_SUBREDDITS=programming,technology,pathofexile,MachineLearning,selfhosted
HN_KEYWORDS=LLM,AI,GPT,Claude,Machine Learning,Neural
ARXIV_CATEGORIES=cs.AI,cs.CL
MOOD_CHECK_TIME=21:00
```

Новая зависимость:
```
feedparser>=6.0.0
```

## Архитектура

```
ContentFeedManager (symbiont/feeds.py)
├── register_feed() / get_feeds() / has_feed()
├── initialize() — loads/creates feed_configs in DB
├── check_feed(name) — fetch → dedup → send to Telegram
├── toggle_feed(name, bool) — enable/disable in DB
└── get_feed_status() — for /feeds command + tools

9 Feeds:
├── NasaApodFeed (24h) — api.nasa.gov
├── LichessPuzzleFeed (24h) — lichess.org
├── StoicQuoteFeed (24h) — stoic-quotes.com + fallback
├── RedditFeed (4h) — reddit.com JSON
├── HackerNewsFeed (2h) — hn.algolia.com
├── RSSFeed: google_news (2h)
├── RSSFeed: naked_science (6h)
├── RSSFeed: arxiv_ai (12h), arxiv_cl (12h)
└── RSSFeed: e1_ekb (4h)
```

Принципы:
- 0 дополнительных токенов в обычных промптах
- Фиды работают через scheduler → напрямую в Telegram (минуя LLM)
- LLM только для утреннего брифинга (1 раз/день)
- Каждый source = отдельный модуль, вкл/выкл через feed_configs

## Известные проблемы / TODO

- [ ] Протестировать end-to-end (запуск, фиды, брифинг с новыми секциями)
- [ ] Зарегать NASA API key на api.nasa.gov
- [ ] pip install feedparser httpx (если не установлены)
- [ ] Добавить feed_configs, content_items, mood_log в Supabase schema.sql
- [ ] NewsMonitor: персистить _seen_urls между рестартами (carry-over from Phase 3)
