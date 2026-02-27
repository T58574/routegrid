# Session 21 — 2026-02-26 — Фикс Anthropic setup, удаление OAuth

## Что сделано

**FIX: `cli/setup.py` — полная переработка setup anthropic**
- Старый `_try_claude_setup_token()` запускал `claude setup-token` как subprocess — команда не работала (не выводила токен в stdout)
- Попытка читать OAuth токен из `~/.claude/.credentials.json` — токен найден, но **Anthropic API не поддерживает OAuth аутентификацию** (ответ: "OAuth authentication is currently not supported.")
- Попытка использовать `auth_token` параметр SDK (вместо `api_key`) — ответ: "OAuth authentication is currently not supported."
- **Вывод:** Claude Code OAuth токены (`sk-ant-oat01-*`) предназначены только для Claude Code CLI, не для Messages API. Anthropic также начал банить аккаунты за использование OAuth через third-party прокси (OpenClaw и т.д.)

**REFACTOR: `cli/setup.py` — упрощён до прямого ввода API ключа**
- Удалена функция `_try_claude_setup_token()` (сломанный subprocess)
- Удалена функция `_try_claude_credentials()` (OAuth не работает)
- Удалена константа `CLAUDE_CREDENTIALS`
- Удалены импорты `json`, `time`, `subprocess`, `Text`
- `_test_anthropic_token()` → `_test_anthropic_key()` — убрана OAuth-ветка с `auth_token`
- `setup_anthropic()` упрощён: одношаговый ввод API ключа (console.anthropic.com → Settings → API Keys)
- Описание в COMMANDS обновлено: "Setup Anthropic Claude API key"

**FIX: `providers/anthropic_provider.py` — откат OAuth изменений**
- Промежуточно добавлялась OAuth-ветка (`auth_token` для `sk-ant-oat01-*`) — откачено, т.к. не поддерживается API

**CONFIG: `.env` — добавлен Anthropic free-tier API ключ**
- `ANTHROPIC_API_KEY=sk-ant-api03-...` (free tier, требует пополнения credits для работы)

## Изменённые файлы
- `cli/setup.py` — полная переработка (удалён OAuth, упрощён flow)
- `providers/anthropic_provider.py` — временно изменён, откачен
- `.env` — добавлен `ANTHROPIC_API_KEY`

## Известные проблемы / TODO
- Anthropic API ключ free-tier — нулевой баланс ("Your credit balance is too low"). Требуется пополнить credits на console.anthropic.com
- До пополнения Anthropic провайдер недоступен, NEXUS роутит через Groq/Gemini/Cerebras/OpenRouter
