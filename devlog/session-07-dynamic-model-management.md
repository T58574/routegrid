# Session 7 — 2026-02-26 — Dynamic Model Management

## Что сделано

REFACTOR: Полная перестройка системы управления моделями — из хардкода в конфиг-драйвен архитектуру.

- **FEAT: `data/models.yaml`** — единый конфиг-файл, описывающий все провайдеры, модели, цепочки (heavy/light по TaskType), лимиты, quirks, routing table
- **FEAT: `providers/quirks.py`** — система хуков для провайдер-специфичного поведения. 5 quirks: ToolUseFailedRetry, TPMShortRetry, DailyRequestTracker, DailyTokenTracker, TPMTracker
- **FEAT: `providers/openai_provider.py`** — GenericOpenAIProvider, один класс заменяющий 3 отдельных (Groq, Cerebras, OpenRouter). Конфигурируется из YAML
- **FEAT: `providers/loader.py`** — парсер YAML + фабрика провайдеров. Авто-инъекция quirks на основе limits
- **REFACTOR: `providers/gemini_provider.py`** — принимает model chains и limits из конфига (backward compatible)
- **REFACTOR: `core/router.py`** — ProviderRouter принимает routing tables в __init__, добавлен update_config() для hot-reload
- **REFACTOR: `main.py`** — динамическая инициализация провайдеров через loader вместо хардкоженного списка
- **DELETE: `providers/groq_provider.py`, `providers/cerebras_provider.py`, `providers/openrouter_provider.py`** — заменены GenericOpenAIProvider

## Новые файлы
- `data/models.yaml` — конфиг моделей (185 строк)
- `providers/quirks.py` — quirks система (214 строк)
- `providers/openai_provider.py` — GenericOpenAIProvider (183 строки)
- `providers/loader.py` — loader/фабрика (140 строк)

## Изменённые файлы
- `providers/gemini_provider.py` — добавлен config param в __init__
- `core/router.py` — routing tables из конфига
- `main.py` — loader вместо хардкоженных импортов

## Удалённые файлы
- `providers/groq_provider.py`
- `providers/cerebras_provider.py`
- `providers/openrouter_provider.py`

## Архитектура

Было:
```
Модели хардкожены в 4 Python файлах → правка кода + рестарт
```

Стало:
```
data/models.yaml → loader.py → GenericOpenAIProvider / GeminiProvider → Router
                                     ↕
                              providers/quirks.py (хуки для специфики)
```

Добавить модель = строка в YAML. Добавить OpenAI-compatible провайдер = секция в YAML (ноль Python).

## QA результаты
- Cerebras supports_tools: false (сохранён из session-06)
- ToolUseFailedRetry: guard от бесконечного retry при пустой цепочке
- GeminiProvider.stream(): добавлен tools param для интерфейс-совместимости
- loader.py: Path(__file__) вместо relative path

## Известные проблемы / TODO
- [ ] `/models` Telegram-команда для hot-reload (update_config() готов)
- [ ] Auto-discovery: GET /v1/models для авто-обнаружения новых моделей
- [ ] stream() не вызывает quirk.on_response() — quota tracking пропускает streaming ответы (было и раньше)
- [ ] google.generativeai deprecated — нужна миграция на google.genai
