# NEXUS — Claude Code Instructions

> **Полная документация проекта: `NEXUS.md`** — прочитай первым делом.
> Этот файл содержит только специфичные для Claude Code правила.

## Git
- **Single branch: `main`** — no feature branches, no branching workflow
- Commit and push directly to main
- Never create feature/fix/dev branches

## Claude Code Ecosystem (`.claude/`)
- **Hooks** (`settings.json`): SessionStart (load status.md), Stop (Telegram notify + devlog reminder), PostToolUse Edit|Write (syntax check + ruff format), PreToolUse Bash (LLM gate for destructive cmds)
- **Hook scripts** (`hooks/`): `check_syntax.py`, `notify_telegram.py`, `ruff_format.py`
- **Agents** (`agents/`): `reviewer.md` (read-only, sonnet — security/quality), `explorer.md` (read-only, haiku — fast nav), `debugger.md` (full tools, sonnet — REPRODUCE→DIAGNOSE→FIX→VERIFY)
- **Commands** (`commands/`): `verify.md` — 5-phase quality gate (syntax → imports → lint → diff → summary)
- **MCP servers** (`data/mcp_servers.yaml`): filesystem, context7, server-github (disabled), server-memory, sequential-thinking (disabled)

## DevLog — ОБЯЗАТЕЛЬНО

**После КАЖДОЙ сессии:**
1. Создать `devlog/session-NN-<описание>.md` по шаблону из `devlog/CLAUDE.md`
2. Обновить `devlog/status.md` — актуальный снапшот
3. Обновить `devlog/CLAUDE.md` — добавить файл в список
4. **Обновить `NEXUS.md`** — если изменилась структура/правила/статистика (это мастер-документ проекта)

Записывать: FEAT/FIX/REFACTOR + файлы + env-переменные.

## Environment
See `.env.example` for API keys and `config.py` for all settings with defaults.
