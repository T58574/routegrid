# DevLog — Структура

Логи разработки NEXUS. Один файл = одна сессия.

## Формат имени файла
`session-NN-<краткое-описание>.md`

## Структура сессии
```
# Session N — YYYY-MM-DD — Заголовок

## Что сделано
FEAT/FIX/REFACTOR записи с файлами и деталями

## Новые файлы
Список созданных файлов

## Изменённые файлы
Список модифицированных файлов

## Конфиг (если менялся)
Новые env-переменные

## Известные проблемы / TODO
Что осталось
```

## Файлы

### Архив (session 01–18)
Фундамент проекта: init, провайдеры, тулы, scheduler, rate limits, config-driven модели, quirks, auto-continue, critical fixes (phases 1-2), symbiont (phase 3), token optimization, content platform (phase 4), interactive guide, Web UI + security review, Open-Meteo weather.

### Мета
- `status.md` — Актуальный снапшот состояния проекта (обновлять!)
