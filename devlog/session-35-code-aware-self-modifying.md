# Session 35 — 2026-02-27 — Code-Aware Self-Modifying NEXUS

## Что сделано

### FEAT: edit_file tool (`tools/file_management.py`)
- `_PROJECT_ROOT` — автоопределение корня проекта
- `_validate_edit_path()` — валидация: проектная папка + safe dirs, блокировка sensitive файлов
- `edit_file(path, old_text, new_text)` — find-and-replace с точным совпадением (1 вхождение), создание нового файла если old_text="" и файл не существует
- Ошибки: 0 matches → показывает начало файла, >1 → просит больше контекста

### FEAT: list_project tool (`tools/file_management.py`)
- `list_project(path, depth)` — tree walk от PROJECT_ROOT
- Фильтрация: __pycache__, .git, node_modules, .venv, hidden files
- Глубина 1-4, форматированное дерево с размерами файлов и счётчиком элементов в папках

### FEAT: "code" tool group (`tools/registry.py`)
- Группа `code`: {edit_file, list_project}
- Описание: "Редактирование кода, структура проекта"
- Включена по умолчанию, видна в Web UI Settings

### FEAT: NEXUS.md injection в системный промпт (`core/context.py`)
- `_nexus_md` / `_project_root` поля в ConversationContext
- `load_nexus_md(project_root)` — загрузка + кеш (max 2500 chars)
- `reload_nexus_md()` — перечитать с диска без рестарта
- Инжекция как `<project_knowledge>` блок после habits context
- SYSTEM_PROMPT обновлён: "Telegram" → "Web UI", добавлена строка про code editing

### FEAT: Sub-agent personas (`core/subagent.py`, `core/planner.py`)
- 4 персоны: default (все тулы), researcher (read-only), executor (все тулы), verifier (read + shell)
- `persona` параметр в SubAgent.__init__, фильтрация tools_schema по whitelist
- `persona` поле в ParallelPlanStep dataclass
- Проброс persona через SubAgentCoordinator

### FEAT: /api/nexus-md/refresh endpoint (`interfaces/web_server.py`)
- POST /api/nexus-md/refresh — перечитать NEXUS.md с диска

### FEAT: NEXUS.md rewrite
- Полная переработка: структура проекта, directory map, key patterns, code editing flow, правила

## Новые файлы
- `devlog/session-35-code-aware-self-modifying.md`

## Изменённые файлы
- `tools/file_management.py` — +edit_file, +list_project, +_PROJECT_ROOT, +_validate_edit_path, +_tree_walk
- `tools/registry.py` — +code group
- `core/context.py` — +load_nexus_md, +reload_nexus_md, +_nexus_md, updated SYSTEM_PROMPT
- `core/subagent.py` — +_PERSONAS dict, +persona param, tool filtering by persona
- `core/planner.py` — +persona field in ParallelPlanStep
- `main.py` — +os import, +context.load_nexus_md() call
- `interfaces/web_server.py` — +/api/nexus-md/refresh endpoint
- `NEXUS.md` — полная переработка

## Известные проблемы / TODO
- [ ] Персоны саб-агентов пока не назначаются автоматически планировщиком — LLM prompt для create_parallel_plan не генерирует persona field
- [ ] Web UI кнопка для refresh NEXUS.md (сейчас только API endpoint)
