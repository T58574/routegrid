# Session 11 — 2026-02-26 — Critical Bugfixes + Hybrid Summarization

## Что сделано

### FIX: Token-based summarization broken (batch_size = 0)
- `core/context.py`: `maybe_summarize()` — when token trigger fires (>12K) but message count ≤ max_messages (30), batch_size was 0
- FIX: `batch_size = max(len(self.messages) - self.max_messages, len(self.messages) // 3)` — ensures meaningful batch

### FEAT: Hybrid observation masking
- `core/context.py`: Phase 1 in `maybe_summarize()` — old tool results (>200 chars, older than last 10 messages) get replaced with compact placeholder `[Tool result — N chars, masked]`
- Re-checks token estimate after masking — skips expensive LLM summarization if masking was enough
- Phase 2: LLM summarization only for remaining overflow
- Inspired by JetBrains research: masking > LLM summarization for cost reduction

### FIX: `_summarizer` → `summarizer` naming mismatch
- `interfaces/telegram_bot.py:413`: `orchestrator.context._summarizer.configure()` → `orchestrator.context.summarizer.configure()`
- Would have caused AttributeError on `/models reload`

### FIX: cb_retry race condition
- `interfaces/telegram_bot.py:684-690`: Context mutation now wrapped in `async with orchestrator._lock:`
- Lock released before `_stream_to_message` call (which acquires lock again via process_message_stream)

### FIX: Task_brief leak on cancel
- `core/orchestrator.py`: All cancel paths (early cancel, mid-stream cancel) now clear `self.context.task_brief = ""` before return
- Previously task_brief leaked into all subsequent messages after cancellation

### FIX: Lock timeout protection
- `core/orchestrator.py`: Both `process_message()` and `process_message_stream()` use `asyncio.wait_for(self._lock.acquire(), timeout=120)` + `try/finally: self._lock.release()`
- Prevents deadlock if a provider blocks indefinitely

### FIX: Gemini retry sleep cap
- `providers/gemini_provider.py:191`: Changed `retry_secs <= 30` to `retry_secs <= 5`
- For >5s delays, falls through to model cooldown + chain rotation (handled by router)
- Previously could sleep 30s inside orchestrator lock, blocking entire bot

### FIX: Skills length gate raised
- `core/skills.py:296`: Changed `> 8 words / > 80 chars` to `> 12 words / > 120 chars`
- Reduces false negatives (valid short skill commands getting rejected)

## Изменённые файлы
- `core/context.py` — hybrid masking + batch_size fix
- `core/orchestrator.py` — lock timeout, task_brief cancel fix
- `interfaces/telegram_bot.py` — summarizer naming, cb_retry lock
- `providers/gemini_provider.py` — retry cap 5s
- `core/skills.py` — length gate 12/120

## Известные проблемы / TODO
- [ ] Phase 3: Smart intent detection (replace skills for complex phrases)
- [ ] Phase 3: Stream with tools support
- [ ] Phase 3: Proactive behavior (digest, auto-suggest)
- [ ] `openai_provider.py:130`: `"rate" in error_str` false-positive detection
- [ ] `router.py:131-141`: Last-resort doesn't check `has_tpm_budget`
- [ ] `sqlite_backend.py`: Connection churn (3 new connections per turn)
- [ ] Dual SQLite paths (`db.py` with lock vs `sqlite_backend.py` without lock)
