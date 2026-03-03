# NEXUS — Codex Instructions

> **Полная документация проекта: `NEXUS.md`** — прочитай первым делом.
> Этот файл содержит только специфичные для Codex правила.

## Project
Personal Jarvis-style AI assistant. Python 3.12+, FastAPI, asyncio, SQLite.
Run: `python main.py` | Web UI: http://localhost:8765

## Git
- **Single branch: `main`** — no feature branches
- Commit and push directly to main

## Key Conventions
- All tool functions: `async`, return `str` in English
- Tool schemas must NOT have `"default"` fields (breaks Groq/Gemini)
- Config-driven: all LLM config in `data/models.yaml`, never hardcode in Python
- System/tool/orchestrator messages in English, UI strings in Russian
- `web_server.py` is thin layer — all logic in orchestrator/memory/symbiont
- Singleton DB pool: use `memory.db.get_connection()`, never create own connections
- All `marked.parse()` wrapped in `DOMPurify.sanitize()` in frontend

## Code Editing Pattern
1. Read before editing — understand the full file context
2. Minimal diffs — change only what's needed
3. Maintain async — all I/O operations use `await`
4. No new dependencies without explicit approval
5. No refactoring unless explicitly requested

## Testing
```bash
python -c "import main"          # import validation
python -m ruff check .           # lint
python -m py_compile <file>      # syntax check
```

## DevLog
После каждой сессии обновить:
1. `devlog/session-NN-<описание>.md`
2. `devlog/status.md`
3. **`NEXUS.md`** — если изменилась структура/правила/статистика

## Environment
See `.env.example` for API keys and `config.py` for all settings with defaults.
