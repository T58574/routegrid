# NEXUS — Текущий статус

**Обновлено:** 2026-03-03 (14:20)

## Состояние
Все основные компоненты работают. ReAct оркестратор с multi-step planning + parallel sub-agents (4 персоны), 9 LLM провайдеров (~43 модели), 37+ тулов, Web UI (10+ разделов), симбионт (3 монитора + habits + briefing), 9 контент-фидов, TTS (edge-tts + ElevenLabs), STT (Groq Whisper). Telegram — alert-only. NEXUS знает свой код и может его редактировать (edit_file + list_project + NEXUS.md injection). MCP Factory: создание кастомных MCP серверов через Web UI визард + hot-deploy + AI code generation + validation pipeline. Claude Code ecosystem: 5 hooks (syntax, ruff, Telegram, branch guard, destructive cmd gate), 3 агента (reviewer/explorer/debugger), /verify skill, 5 MCP серверов. Gamification: RPG-стиль прогресс трекинг с XP, уровнями, достижениями, стриками. Models Config UI: полноценное управление models.yaml через Web UI (4 таба: overview с health dashboard + test кнопки, providers, routing, YAML editor). Provider failover: 3-уровневая классификация ошибок (daily exhaustion / too large / temporary rate limit), auto-disable провайдера на 1h при daily limit, same-provider fallback guard. Soul Engine: personality/sentiment/relationship tracking + nightly self-reflection. Memory System: 3-layer (core memory + semantic facts + episodic) с LLM extraction + maintenance decay.

## Статистика
- Python-файлов: ~58 | Тулов: 37 native (+ MCP external) | LLM моделей: ~43 (9 провайдеров)
- SQLite таблиц: 25 | REST endpoints: 48+ | ENV: 32 | Фидов: 9

## Последние изменения (session 45)
- FIX (critical): Agentic loop '"done"' response error — architect response validation с fallback для string "done". JSON парсер теперь проверяет type после загрузки и конвертирует строку "done" в валидный объект `{"done": true, ...}`.
- FIX (critical): Logging silent failures — stderr output вместо `pass` в _DailyJsonHandler.emit(), startup verification logs dir writeability, startup confirmation message. Теперь любые logging ошибки видны сразу.
- IMPROVE: Exception tracebacks в error logging — added `exc_info=True` к logger.error/warning в _run_agentic_loop, much лучше visibility для debugging.

## Предыдущие (session 44)
- FIX (critical): SQLite connection pooling — singleton `_PooledConnection` proxy в `memory/db.py`.
- FIX (critical): Dual SQLite path unified — `sqlite_backend.py` → общий `get_connection()`.
- FIX: Router last-resort проверяет `has_tpm_budget()`.
- FIX: `close_pool()` в `main.py` shutdown.

## Активные TODO

### Высокий
- [ ] End-to-end тест (запуск, фиды, брифинг, mood check)
- [ ] Web UI для Core Memory / Soul (backend API ready)

### Средний
- [ ] MCP Factory: авто-установка pip зависимостей для сгенерированных серверов
- [ ] MCP Factory: полная валидация (start server + list_tools + shutdown)
- [ ] Gamification: интеграция прогресса в утренний брифинг

### Низкий / идеи
- [ ] Models Config: autocomplete для model names при добавлении в chain
- [ ] Models Config: debounced auto-validate в YAML editor
- [ ] Gamification: max level "0/0 XP" cosmetic fix
- [ ] Gamification: регистрация других проектов через Web UI
- [x] ~~`router.py`: last-resort doesn't check has_tpm_budget~~ (fixed session 43)
- [x] ~~`sqlite_backend.py`: connection churn (3 new per turn)~~ (fixed session 43)
- [x] ~~Dual SQLite paths (db.py with lock vs sqlite_backend.py without)~~ (fixed session 43)
- [x] ~~Connection pooling для soul/core_memory/fact_store~~ (fixed session 43)
- [ ] Плагинная система для тулов
- [ ] Мультиязычный системный промпт
- [ ] Web UI: cancel во время стриминга
- [ ] Web UI: deduplicate voice recording logic
- [ ] Web UI: mood check UI (сейчас только Telegram)
- [ ] Web UI: Fira Code CDN для code блоков (сейчас system fallback)
- [ ] Steam price monitor
- [ ] LLM-powered content ranking по привычкам
- [ ] Smart delivery timing по паттернам активности

## Latest Update (Session 53, 2026-03-03)
- Completed real e2e smoke test of collaboration flow with live PR creation (`PR #1`).
- Fixed script reliability issues:
  - `scripts/setup-collab.ps1`: corrected git helper argument passing; reviewer auto-detection from `.github/CODEOWNERS`
  - `scripts/submit-pr.ps1`: robust gh wrappers (`required` vs `optional` calls), no hard-fail on reviewer/label optional operations
- Fixed org reviewer compatibility:
  - reviewer request no longer assumes repo owner is a user (works for org-owned repos)
- Fixed owner alert workflow in private repo:
  - added `contents: read` permission to `.github/workflows/pr-owner-alert.yml`
  - reviewer mention/request resolved from `.github/CODEOWNERS`
- Updated docs to simpler setup:
  - `README.md`, `docs/github-collaboration.md`, `NEXUS.md`
  - setup command now: `powershell -ExecutionPolicy Bypass -File scripts/setup-collab.ps1`
- Validation passed: `python -c "import main"`, `python -m ruff check .`, PowerShell syntax checks.

## Previous Update (Session 52, 2026-03-03)
- Added "simple mode" team collaboration automation:
  - Local git push guard: `.githooks/pre-push` blocks direct push to `main`/`master`
  - One-time teammate setup: `scripts/setup-collab.ps1`
  - One-command submit flow: `scripts/submit-pr.ps1` via `git submit`
- Added owner alert workflow:
  - `.github/workflows/pr-owner-alert.yml`
  - On PR open/update: requests owner review and posts owner mention with changed-file summary
- Updated docs for zero-friction onboarding:
  - `docs/github-collaboration.md` (simple mode walkthrough)
  - `README.md` (quick teammate setup commands)
- Updated `NEXUS.md` to include `.githooks/`, `scripts/`, and owner alert workflow.
- Validation passed: `python -c "import main"`, `python -m ruff check .`.

## Previous Update (Session 51, 2026-03-03)
- Added GitHub collaboration automation for owner-reviewed team workflow:
  - CI checks workflow: `.github/workflows/pr-checks.yml`
  - Optional label-driven auto-merge workflow: `.github/workflows/auto-merge.yml` (label: `automerge`)
  - CODEOWNERS: `.github/CODEOWNERS`
  - PR template: `.github/pull_request_template.md`
  - Setup guide: `docs/github-collaboration.md`
- Updated `NEXUS.md` with `.github` architecture and collaboration notes.
- Validation passed: `python -c "import main"`, `python -m ruff check .`.

## Previous Update (Session 50, 2026-03-03)
- Added Orchestrator history status filters in UI: `all/completed/failed/cancelled/running`.
- Added one-click `Авто-исправление` rerun action in final result panel.
- Auto-fix rerun now composes a remediation goal from previous report diagnostics and starts a new run immediately.
- Validation passed: `node --check web/js/orchestrator.js`, `python -c "import main"`.

## Previous Update (Session 49, 2026-03-03)
- Multi-Orchestrator UX improved after run completion: final output now includes 3 interactive next-step commands generated from the report text (failure / partial / success aware).
- Fixed final-result copy reliability in Orchestrator UI with clipboard fallback (`execCommand('copy')`) when `navigator.clipboard` is unavailable.
- Backend persistence hardened for all run outcomes:
  - `cancelled` and `failed` runs now always complete in DB.
  - Error/cancel text is stored in `final_output` + `error_message`.
  - Step counts are preserved for non-success exits.
- History restore now falls back to `error_message` when `final_output` is empty, so diagnostics remain visible.
- Desktop chat width increased (`chat-wrapper` + `log-open` state) for better readability and less horizontal crowding.
- Validation passed: `python -m py_compile interfaces/web_server.py`, `python -c "import main"`, `python -m ruff check .`, `node --check web/js/orchestrator.js`.

## Previous Update (Session 48, 2026-03-03)
- Project-wide Python lint cleanup completed with `ruff`.
- Auto-fixes applied plus manual fixes for import re-exports, undefined note/reminder handlers, bare `except`, and remaining non-auto lint issues.
- Validation passed: `python -m ruff check .` and `python -c "import main"`.

## Previous Update (Session 47, 2026-03-03)
- Multi-Orchestrator now runs a preflight sanitization step for agent model/provider settings before execution.
- Added invalid-model auto-fallback: agent retries once with backend default model when model ID is stale/invalid.
- Added deterministic failure guardrails: if all agents fail, synthesis is skipped and a grounded incident report is returned.

