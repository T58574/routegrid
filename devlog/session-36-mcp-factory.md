# Session 36 — 2025-02-27 — MCP Factory: Custom Server Builder

## Что сделано

FEAT: MCP Factory — система создания кастомных MCP серверов
- Scaffold новых MCP серверов из визарда (FastMCP, Python)
- Hot-deploy без перезапуска NEXUS (через MCPManager.install_server)
- Код-редактор прямо в Web UI (модальное окно с textarea)
- LLM-tool `mcp_factory` (4 действия: create, list, deploy, remove)
- Tool group "factory" в реестре (toggleable в UI)
- 6 REST endpoints для фронтенда

FEAT: Web UI — 3-шаговый визард создания MCP серверов
- Шаг 1: Имя + описание (с валидацией и подсказками)
- Шаг 2: Добавление инструментов (ручной ввод + шаблоны CRUD/Read-only/API)
- Шаг 3: Ревью + кнопка создания
- Секция "Мои серверы" с бейджами DRAFT/LIVE
- Кнопки: Код (редактор), Деплой (hot-connect), Отключить
- Шаблоны автоименования тулов по названию сервера

## Новые файлы
- `mcp_factory/__init__.py` — модуль-экспорт
- `mcp_factory/builder.py` — ядро: scaffold, deploy, remove, list, code generation
- `tools/factory_tools.py` — LLM tool wrapper + set_mcp_manager_ref()

## Изменённые файлы
- `tools/registry.py` — группа "factory" + import factory_tools в register_all_tools
- `main.py` — import set_mcp_manager_ref, вызов после инициализации MCPManager
- `interfaces/web_server.py` — 6 endpoints: GET/POST factory/servers, create, deploy, remove, code
- `web/js/marketplace.js` — визард (3 шага), список серверов, код-модалка, шаблоны
- `web/css/components/marketplace.css` — стили фабрики (~300 строк)

## Архитектурные решения
- `sys.executable` для subprocess серверов — гарантирует тот же Python/venv что и NEXUS
- Реиспользует `mcp_client/installer.py` (add/remove_server_to_yaml) вместо дублирования
- Реиспользует `MCPManager.install_server()` для hot-connect
- Registry (`mcp_servers/_registry.json`) отделён от основного mcp_servers.yaml
- Серверы в `mcp_servers/<name>/server.py` — standalone FastMCP процессы
- Принцип "factory = boilerplate, LLM = brain": фабрика генерит скелет, NEXUS через edit_file пишет логику

## Конфиг
Новых env-переменных нет.

## Известные проблемы / TODO
- [ ] Нет автоматического создания venv для кастомных серверов (используют основной Python)
- [ ] Нет syntax check перед deploy (ошибки ловятся на этапе connect)
- [ ] Code editor — plain textarea, нет подсветки синтаксиса
