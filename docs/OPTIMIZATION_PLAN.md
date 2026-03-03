# NEXUS Optimization Plan

## Current baseline (2026-03-03)
- Total Python LOC: 24,427
- Total JS LOC: 13,018
- Total CSS LOC: 8,388
- Largest files:
1. `interfaces/web_server.py` (3,591 LOC)
2. `core/orchestrator.py` (1,857 LOC)
3. `tests/test_e2e_smoke.py` (1,107 LOC)
4. `mcp_factory/builder.py` (700 LOC)
5. `tools/file_management.py` (628 LOC)

## Main goals
1. Reduce active code surface by 25-35% without feature loss.
2. Minimize token/context overhead for agents by shrinking module size and dependency fan-out.
3. Make architecture health visible and continuously measurable in UI.

## Optimization strategy

### Phase 1: High-impact decomposition (week 1)
1. Split `interfaces/web_server.py` into feature routers:
- `interfaces/api/chat.py`
- `interfaces/api/architecture.py`
- `interfaces/api/memory.py`
- `interfaces/api/system.py`
2. Keep `create_web_app` as a thin composition root only.
3. Introduce shared helpers for repeated DB CRUD patterns.

Expected impact:
- `web_server.py` down from ~3.5k to <900 LOC.
- Lower cognitive load and easier test targeting.

### Phase 2: Orchestrator simplification (week 1-2)
1. Extract `_agent_loop` stages from `core/orchestrator.py` into:
- planning stage
- tool-execution stage
- response synthesis stage
2. Convert implicit dict payloads into small typed schemas/dataclasses.
3. Isolate retry/fallback logic into reusable policy helpers.

Expected impact:
- `core/orchestrator.py` down by 30-40%.
- Better reliability and easier profiling.

### Phase 3: Tool layer cleanup (week 2)
1. Merge duplicate CRUD-style patterns across:
- `tools/notes.py`
- `tools/reminders.py`
- `tools/app_database.py`
2. Remove dead or legacy tools not used by router/tool registry.
3. Introduce `ToolService` adapters to avoid direct DB/file coupling in tool functions.

Expected impact:
- Fewer low-value wrappers, smaller import graph, lower token noise.

### Phase 4: Frontend modularization (week 2-3)
1. Split heavy UI modules (`web/js/dashboard.js`, `web/js/chat.js`) into feature slices.
2. Keep page-level modules under 500 LOC target.
3. Move repeated inline styles and controls into reusable UI helpers.

Expected impact:
- Faster navigation in code, easier hotfixes, smaller diff blast radius.

### Phase 5: Test and config footprint control (week 3)
1. Split `tests/test_e2e_smoke.py` into scenario-focused test files.
2. Move large static payloads/fixtures out of test code.
3. Reduce oversized config/data blobs where possible (`data/apps.json`).

Expected impact:
- Faster CI selection, lower review overhead, cleaner contexts.

## Guardrails (automation)
1. Keep architecture score >= 80.
2. Fail CI warning (non-blocking) when:
- module LOC > 2,000
- file LOC > 900
- function LOC > 120
- outbound deps > 6
3. Review top 5 hotspots weekly from architecture audit.

## New automation implemented
1. Static architecture audit module:
- `core/architecture_audit.py`
- Computes module metrics, dependency edges, hotspot files/functions, and recommendations.
2. API endpoints:
- `GET /api/architecture` now includes `audit` payload and supports `?refresh=1`.
- `GET /api/architecture/audit` returns detailed audit directly.
3. Architecture UI:
- Adds summary cards (score/modules/LOC), hotspot list, refresh action, and per-module audit hints.

## Recommended next execution order
1. Extract routers from `interfaces/web_server.py`.
2. Refactor `_agent_loop` into staged pipeline.
3. Apply tool-layer deduplication.
4. Run targeted performance and regression checks after each phase.
