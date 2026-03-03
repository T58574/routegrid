# NEXUS — Текущий статус

**Обновлено:** 2026-03-03 (16:25)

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

## Latest Update (Session 56, 2026-03-03)
- Fixed repeated heavy-backend failures in Multi-Orchestrator for `codex_cli`/`claude_code_cli`:
  - backend-specific prompt limits now apply (`codex_cli` stricter than Claude).
  - codex execution now compacts full payload (`system_prompt + task prompt`) before CLI call.
  - overflow-classified failures (`separator/chunk/context`) now trigger one aggressive compaction retry.
- Added timeout safety caps during agent normalization:
  - `provider_api<=300s`, `claude_code_cli<=240s`, `codex_cli<=180s`.
- Extended tests in `tests/test_multi_orchestrator_preflight.py`:
  - prompt-overflow retry path
  - codex full-prompt compaction path
  - updated timeout-cap assertion
- Validation passed:
  - `python -c "import main"`
  - `python -m ruff check core/multi_orchestrator.py tests/test_multi_orchestrator_preflight.py`
  - `python -m py_compile core/multi_orchestrator.py tests/test_multi_orchestrator_preflight.py`
  - `python -m pytest -q tests/test_multi_orchestrator_preflight.py`

## Previous Update (Session 55, 2026-03-03)
- Multi-Orchestrator preflight hardened for model IDs across active backends:
  - `claude_code_cli`: invalid model-id format is stripped before run (fallback to CLI default).
  - `codex_cli`: unavailable model overrides are stripped via Codex model-list validation.
  - `provider_api`: existing provider/model chain validation preserved.
- Added heavy-agent smoke gate before large graphs (`>1` agent):
  - one tiny smoke call per unique heavy backend/model pair (`claude_code_cli`, `codex_cli`)
  - one fallback retry with backend default model on `invalid_model`
  - fail-fast deterministic error report if smoke still fails.
- Timeout strategy improved:
  - default agent timeout is now backend-aware when timeout is not explicitly set (`provider_api=150s`, `claude_code_cli=180s`, `codex_cli=180s`)
  - heavy orchestration prompts now use planning-first stage wording + prompt compaction guard for oversized context.
- Added regression tests: `tests/test_multi_orchestrator_preflight.py` (4 tests) for preflight/smoke/timeout behavior.
- Validation passed:
  - `python -c "import main"`
  - `python -m ruff check core/multi_orchestrator.py tests/test_multi_orchestrator_preflight.py`
  - `python -m py_compile core/multi_orchestrator.py tests/test_multi_orchestrator_preflight.py`
  - `python -m pytest -q tests/test_multi_orchestrator_preflight.py`

## Previous Update (Session 54, 2026-03-03)
- Added one-click chat action `Проверить и запушить` (chat header button) for verified check/commit/push flow.
- Added new script `scripts/check-and-push.ps1`:
  - runs `python -c "import main"` + `ruff` on changed Python files
  - commits local changes when present
  - pushes current branch with controlled `--no-verify`
  - emits structured JSON summary for UI
- Added backend endpoint `POST /api/git/check-and-push` (`interfaces/api/system.py`):
  - async execution, lock against parallel runs, structured error/report handling
- Improved frontend HTTP error handling (`web/js/api.js`) to surface backend `detail/error/message`.
- Updated collaboration setup and docs:
  - `scripts/setup-collab.ps1` now adds `git ship`
  - `README.md`, `docs/github-collaboration.md`, `NEXUS.md`
- Validation:
  - Passed: `python -c "import main"`, `python -m py_compile interfaces/api/system.py`, `python -m ruff check interfaces/api/system.py`, `node --check web/js/api.js`, `node --check web/js/chat.js`, PowerShell parse checks
  - Known pre-existing failure: global `python -m ruff check .` fails in unrelated file `core/soul.py` (unused import)

## Previous Update (Session 53, 2026-03-03)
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


