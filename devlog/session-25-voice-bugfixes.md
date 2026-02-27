# Session 25 — 2026-02-26 — Voice Bugfixes (CSP, Race Condition, Error Handling)

## Что сделано

### FIX: CSP блокировал TTS audio playback (web_server.py)
- **Корневая причина**: `Content-Security-Policy` не содержал `media-src blob:` — `new Audio(blobURL)` блокировался браузером
- Ошибка: `MEDIA_ELEMENT_ERROR: Media load rejected by URL safety check` (code 4, NETWORK_NO_SOURCE)
- Добавлен `media-src 'self' blob:` в CSP middleware
- TTS теперь корректно воспроизводит аудио через blob URL

### FIX: Race condition при клике на mic-кнопку (chat.js)
- Быстрые повторные клики вызывали множественные `getUserMedia()` запросы одновременно
- Добавлен `_micStarting` guard flag: блокирует повторный вызов `_startRecording()` пока `getUserMedia` pending
- Сбрасывается при успешном старте записи и при ошибке доступа к микрофону

### FIX: Audio error handling в TTS playback (chat.js)
- Добавлен `error` event listener на `Audio` element — сбрасывает кнопку в idle при decode/network ошибке
- `audio.play()` promise catch — обрабатывает autoplay policy rejection и другие play-time ошибки
- Корректная очистка `URL.revokeObjectURL()` во всех error paths

## Новые файлы
- `devlog/session-25-voice-bugfixes.md`

## Изменённые файлы
- `interfaces/web_server.py` — CSP: добавлен `media-src 'self' blob:`
- `web/js/chat.js` — `_micStarting` guard, audio error/play catch handlers

## Известные проблемы / TODO
- [ ] Mic `NotFoundError` на машинах без микрофона — graceful handling есть (_micError), но пользователь должен разрешить доступ к микрофону в браузере
- [ ] Deduplicate voice recording logic (app.js transcribe modal vs chat.js mic button)
