# Session 32 — Token Budget Tracking (TASK-A5)

**Date:** 2026-02-27

## Summary

Implemented full token budget tracking: DB storage, cost calculation, API endpoints, background alerts, and frontend widget with modal.

---

## Changes

### FEAT: Token usage tracking

**memory/budget.py** (new)
- `record_usage(provider, model, input_tokens, output_tokens, cost_usd, session_id)` — inserts into token_usage
- `get_budget_stats()` → today/week/month aggregates + top-5 models
- `get_budget_limits()` / `set_budget_limit()` — CRUD for per-provider limits
- `check_budget_alerts()` — checks both day and month limits, returns providers at ≥80%

**memory/db.py**
- Added `token_usage` table: provider, model, input/output tokens, cost_usd, session_id, created_at
- Added `budget_limits` table: provider (UNIQUE), day_limit_usd, month_limit_usd

**core/orchestrator.py**
- Added `self._session_id = "default"` + `set_session_id()` method
- Added `_get_model_price(model, provider)` — loads pricing from models.yaml, cached in `self._price_cache`
- Added `_record_usage(result)` — async, fire-and-forget via `ensure_future`, swallows errors (debug log)
- `ensure_future(self._record_usage(result))` called after both primary and fallback completion paths

**data/models.yaml**
- Added `input_price_per_1m: 0.0` and `output_price_per_1m: 0.0` to all ~35 model_metadata entries
- All current providers are free-tier, prices default to 0.0

### FEAT: Budget API endpoints

**interfaces/web_server.py**
- `GET /api/budget/stats` — returns period stats
- `GET /api/budget/limits` — returns per-provider limits
- `POST /api/budget/limits` — sets limits; validates `provider` field (400 on missing)
- `_budget_monitor()` background task via `@app.on_event("startup")` — checks every 5 min, broadcasts `budget_alert` WS event via notifier

**interfaces/notifier.py**
- Added `send_event(event_type, data)` — broadcasts arbitrary JSON events to all WS clients

### FEAT: Budget frontend widget

**web/js/budget.js** (new) — `NexusBudget` module
- Indicator button in `.header-right` showing `$0.00 / день`, clickable, refreshes every 60s
- Modal with period switcher (today/week/month)
- Provider bars with limit indicators (green/yellow/red at 80%/100%)
- Top-5 models table
- Limits form with save for all providers
- `onBudgetAlert(data)` — shows toast via `NexusApp.showToast`, refreshes data

**web/js/api.js**
- Added `_onBudgetAlert` handler for `budget_alert` WS event type
- Exposed `onBudgetAlert(cb)` setter

**web/js/app.js**
- Wired `onBudgetAlert: function(data) { NexusBudget.onBudgetAlert(data); }` in connectChat
- Added `NexusBudget.init()` call in `init()`
- Exposed `showToast: _showToast` in return statement

**web/index.html**
- Added `<script src="/js/budget.js"></script>`

**web/css/style.css**
- Added budget widget styles: `.budget-indicator-btn`, `.budget-modal-card`, `.budget-period-btn`, `.budget-provider-row`, `.budget-bar-*`, `.budget-table`, `.budget-limits-*`, etc.

---

## Architecture Notes

- Pricing is 0.0 for all current models (all free tiers). Update `model_metadata[model].input_price_per_1m` in models.yaml when adding paid models.
- `isProviderBlocked()` is exposed in NexusBudget but not enforced server-side — cosmetic UI only for now
- Monthly limit alerts work via `check_budget_alerts()` which now checks both day and month limits

## Env Variables

None added.
