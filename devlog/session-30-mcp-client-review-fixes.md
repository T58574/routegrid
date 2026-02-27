# Session 30 — 2026-02-27 — MCP Client: Review + Bugfixes

## Что сделано

### REVIEW — Team review (3 QA агента)
- Полный code review MCP client реализации: 3 параллельных QA агента (bugs, security, architecture)
- Найдено 19 issues, из них 4 CRITICAL, 9 IMPORTANT, 6 SUGGESTION
- Отфильтрованы false positives агентов — 8 из "критических" находок оказались уже реализованы в коде

### FIX — Critical (4)
- **main.py:70-71** — `from mcp_client import MCPManager` перенесён внутрь try/except. Без `mcp` пакета NEXUS падал при старте вместо graceful skip
- **mcp_client/manager.py:120-126** — httpx client leak: `server._http_client` присваивался ПОСЛЕ transport init, при ошибке транспорта httpx клиент утекал. Перенесено сразу после `__aenter__()`
- **mcp_client/manager.py:19-27** — `_http_client: Any = None` добавлен в dataclass `MCPServerConnection`. Убраны все `hasattr()` guards
- **web/js/dashboard.js:120** — XSS: `p.name` провайдера в innerHTML без `_escHtml()`. Исправлено

### FIX — Important (7)
- **mcp_client/manager.py:178-186** — Truncation до `MAX_TOOLS_PER_SERVER` применялась ДО фильтра `tools_filter`. Теперь фильтр первый, потом лимит
- **mcp_client/manager.py:59-65** — `_reload_locks` не очищались в `stop()`. Добавлен `self._reload_locks.clear()`
- **main.py:79-81** — Partial connection leak: при ошибке `start()` частично подключённые серверы не закрывались. Добавлен `await mcp_manager.stop()` в except
- **interfaces/web_server.py:592-610** — MCP REST endpoints без валидации `{name}`. Добавлен `re.match(r"^[a-z0-9_-]+$", name)` с 400 ответом
- **interfaces/web_server.py:607-609** — Reload endpoint возвращал 500 для несуществующих серверов. Теперь 404 vs 500
- **web/js/dashboard.js:580** — Feed URL без проверки протокола: `javascript:` URL рендерился как ссылка. Добавлена проверка `^https?://` + `rel="noopener noreferrer"`
- **tools/registry.py:98-102** — `register_mcp_group()` сбрасывал disabled состояние при reload. Теперь auto-enable только для новых групп

## Изменённые файлы
- `mcp_client/manager.py` — dataclass fix, httpx leak, locks cleanup, filter ordering
- `main.py` — import inside try/except, partial connection cleanup
- `interfaces/web_server.py` — name validation, 404 vs 500
- `data/mcp_servers.yaml` — `servers: {}` → `servers:` (YAML template fix)
- `web/js/dashboard.js` — XSS escape, URL protocol check
- `tools/registry.py` — group re-enable preservation

## Известные проблемы / TODO (Suggestion tier)
- [ ] Auth token timing attack — использовать `hmac.compare_digest()` вместо `!=`
- [ ] CSP `connect-src ws:` слишком широкий
- [ ] Нет timeout на MCP session init (`server.session.initialize()`)
- [ ] Dashboard делает отдельный API call для MCP серверов вместо использования `get_groups_info()`
- [ ] CLAUDE.md:43 — документация tool groups устарела (10 групп в доках vs 6 в registry)
- [ ] Нет лимита на размер tool result от MCP серверов
- [ ] dashboard.js ~399 — ещё один `target="_blank"` без `rel="noopener"`
