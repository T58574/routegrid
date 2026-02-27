# Session 22 — 2026-02-26 — TTS improvements + HabitTracker automation

## Что сделано

### FEAT: HabitTracker suggest_automation() расширена
- `suggest_automation()` переписана: с одного `morning_crypto` до 8 паттернов
- Новые паттерны: morning_weather, evening_news, frequent_get_system_info, morning_notes, morning_web, evening_crypto, frequent_web_search
- Return type: `str | None` → `list[dict]` с полями `message`, `action`, `monitor_type`
- Действия: `enable_monitor`, `enable_briefing_section`, `suggest_tool`

### FEAT: suggest_automation() подключена к SymbiontEngine
- Новые методы `analyze_habits()` и `check_suggestions()` в `symbiont/engine.py`
- Дедупликация через `_shown_suggestions: set` (in-memory, сбрасывается при рестарте)
- Уведомления через NotificationService (WebSocket + Telegram)
- `scheduler/jobs.py` обновлён: `run_habit_analysis()` делегирует в `engine.analyze_habits()`

### FEAT: ElevenLabs TTS интеграция
- `audio/tts.py` — полная реализация `_synthesize_elevenlabs()` через SDK
- Три режима: `edge` (бесплатный), `elevenlabs` (премиум), `auto` (ElevenLabs с edge-fallback)
- SDK вызов обёрнут в `asyncio.to_thread()` (не блокирует event loop)
- Трекинг квоты: 10K chars/month, warning при 8K
- Все ошибки → graceful fallback на edge-tts
- `config.py`: добавлены `elevenlabs_voice_id`, `tts_provider`

### FEAT: Улучшение естественности речи edge-tts
- Исследование голосов: найден лучший EN голос `en-US-EmmaMultilingualNeural` (рекомендация мейнтейнера edge-tts)
- Дефолтный EN голос обновлён: `AriaNeural` → `EmmaMultilingualNeural`
- **SSML не поддерживается** edge-tts (Microsoft убрал) — вместо этого улучшен `strip_for_tts()`
- Код-блоки → "код пропущен" (а не чтение сырого кода)
- Разрывы абзацев → точки (пауза)
- Переносы строк → запятые (лёгкая пауза)
- Нумерованные списки сохраняются с паузами

### FIX: Неправильный ключ паттерна в suggest_automation
- `frequent_system_info` → `frequent_get_system_info` (реальное имя тула в реестре)

## Изменённые файлы
- `symbiont/habits.py` — расширен `suggest_automation()` (8 паттернов, новый return type)
- `symbiont/engine.py` — `_shown_suggestions`, `analyze_habits()`, `check_suggestions()`
- `scheduler/jobs.py` — `run_habit_analysis()` → делегация в engine
- `audio/tts.py` — ElevenLabs провайдер, `asyncio.to_thread`, dispatch по `tts_provider`
- `config.py` — `elevenlabs_voice_id`, `tts_provider`, новый дефолт EN голоса
- `utils/formatting.py` — `strip_for_tts()` улучшен для натуральной речи
- `.env.example` — новые переменные

## Конфиг
```
ELEVENLABS_VOICE_ID      — ElevenLabs voice ID (default: George JBFqnCBsd6RMkjVDRZzb)
TTS_PROVIDER             — "edge" / "elevenlabs" / "auto" (default: edge)
TTS_VOICE_EN             — default changed to en-US-EmmaMultilingualNeural
```

## Исследования
- `.claude/plans/edge-tts-voices.md` — полный каталог голосов, рекомендации, SSML лимитации

## Известные ограничения
- `_shown_suggestions` in-memory — сбрасывается при рестарте (повторные предложения не критичны)
- ElevenLabs счётчик символов тоже in-memory — не персистится между рестартами
- SSML невозможен в edge-tts — для rich TTS нужен ElevenLabs
