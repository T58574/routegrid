# NEXUS Frontend Architecture

> **Read this first** before modifying any frontend code.

## Stack
- Vanilla JS (no build step, no bundler)
- Modules loaded via `<script>` tags in `web/index.html`
- CSS: `web/css/style.css` (imports components from `web/css/components/`)
- External libs: marked, DOMPurify, highlight.js, D3.js (CDN)

## Directory Structure
```
web/
  index.html              — Entry point, script loading order
  css/
    style.css             — Main stylesheet (imports components)
    components/           — Per-module CSS files
  modules/
    _shared/
      utils.js            — NX.* shared helpers (esc, fmtTokens, el, card, badge, debounce...)
      api.js              — NexusAPI: WebSocket + HTTP client
    app.js                — Shell: 3-screen nav, header, toasts, briefing
    hub.js                — Hub: 4-category card grid with inline expansion
    settings.js           — Settings: 7-tab panel, delegates to sub-renderers
    chat.js               — Chat: messages, streaming, tool display, ReAct plans
    orchestrator.js       — Multi-agent: goal input, decompose, live process view
    dashboard.js          — Dashboard: 13 render functions (status, memory, feeds, tools...)
    cli-settings.js       — Unified CLI settings (Claude/Codex/Cursor/GitHub) — declarative config
    models.js             — LLM models config (4 tabs: overview, providers, routing, YAML)
    soul.js               — Core memory, personality, mood, reflections (4 tabs)
    marketplace.js        — MCP server marketplace + factory wizard
    sessions.js           — Session browser + achievements
    budget.js             — Token budget tracking (modal + header indicator)
    logs.js               — Log viewer + LLM analysis
    graph.js              — Knowledge graph (D3 visualization)
    copilot.js            — In-textarea ghost text, suggestions
    prompts.js            — Prompt CRUD
    macros.js             — Action macro CRUD with drag-drop
    reminders.js          — Reminder scheduling + toasts
    timeline.js           — Activity timeline (daily/weekly/monthly)
    activity-log.js       — Real-time system event log
    progress.js           — Gamification (XP, level, achievements, heatmap)
    poe-dashboard.js      — Path of Exile tactical intelligence (4 tabs: currency, build, items, monitor)
```

## Module Contract
Every module follows this pattern:
```js
/** @module name | One-line description
 * @screen chat|hub|settings    — which screen renders it
 * @api GET/POST /api/...       — backend endpoints used
 * @deps nx-utils, nx-api, ...  — dependencies
 */
window.NexusModuleName = (function() {
    // ... private state and functions ...
    return { render: render, /* public API */ };
})();
```

## Shared Utilities (NX.*)
All modules use `window.NX` instead of local helpers:
- `NX.esc(s)` — HTML escape
- `NX.fmtTokens(n)` — format token count (1.2M, 45K, 123)
- `NX.fmtTime(ms)` — format duration
- `NX.fmtDate(str)` / `NX.fmtDateTime(str)` — format dates
- `NX.el(tag, cls, html)` — create element
- `NX.card(title, cssClass?)` — returns `{ el, header, body }`
- `NX.badge(text, cls?)` — create badge span
- `NX.loading(text?)` / `NX.error(text?)` — loading/error HTML
- `NX.debounce(fn, ms?)` — debounced wrapper
- `NX.normalizeModelList(raw)` — normalize model arrays

## Navigation
3 screens: **Chat** / **Hub** / **Settings**
- `NexusApp.navigate(screen, hint?)` — main router
- Hub cards delegate to module `.render(container)` methods
- Settings tabs delegate to module `.render(container)` methods
- Legacy hashes (29+) mapped in `SECTION_TO_SCREEN` in app.js

## API Client (NexusAPI)
- `NexusAPI.get/post/put/patch/delete(endpoint, body?)` — HTTP
- `NexusAPI.connectChat(handlers)` — WebSocket with auto-reconnect
- `NexusAPI.sendMessage(text, sessionId)` / `cancelMessage()`
- `NexusAPI.postForm(endpoint, formData)` — multipart upload
- Handlers: `onChunk, onTool, onDone, onError, onPlan, onSubagentEvent, ...`

## CLI Settings (cli-settings.js)
Unified module for all CLI backends. Declarative config:
```js
BACKENDS = {
  claude: { api: '/api/claude', cards: ['connection', 'model_preset', 'prompt', 'tools', 'test'], ... },
  codex:  { api: '/api/codex',  cards: ['connection', 'model_select', 'radio_sandbox', ...], ... },
  // ...
}
```
Backward-compatible: `NexusClaudeSettings.render(c)` still works.

## CSS Architecture

### File Headers (AI-friendly)
Every CSS file has a machine-readable header:
```css
/** @file filename.css | One-line description
 *  @screen chat|hub|settings|shell|all
 *  @module ModuleName | module-file.js
 *  @selectors .prefix-*
 */
```

### Import Order (style.css)
`base → shell → core → shared → screens → pages → responsive`

### Design System (base.css)
- `.nx-btn`, `.nx-btn-primary`, `.nx-btn-sm`, `.nx-btn-danger` — buttons
- `.nx-input`, `.nx-textarea` — form fields
- `.nx-badge`, `.nx-badge-warn`, `.nx-badge-error` — badges
- `.nx-progress`, `.nx-progress-bar` — progress bars
- `.nx-card` — card container
- `.nx-divider` — separator
- `.text-muted`, `.text-label`, `.hidden` — utilities

### Shared Form Controls (crud.css)
Used by: macros, prompts, models, soul, marketplace, cli-settings, dashboard
- `.crud-input` — dark inline input (also aliases `.prompt-edit-*`)
- `.crud-btn-submit` — accent outline button (also aliases `.btn-save-prompt`)
- `.crud-btn-cancel` — ghost cancel button (also aliases `.btn-cancel-prompt`)
- `.crud-add-btn`, `.crud-del-btn`, `.crud-checkbox` — CRUD actions

### CLI Settings (cli-settings.css)
Merged from claude-settings + codex-settings + cursor-settings.
All backends share `.claude-cards`/`.claude-card` container. Backend-specific:
- Claude: `.claude-model-btn`, `.claude-tools-grid`, `.claude-prompt-area`
- Codex: `.codex-radio-*`, `.codex-model-row`
- Cursor: `.cursor-toggle-row`
- Shared: `.codex-hint`/`.cursor-hint` (hint text)

### Conventions
- Per-module CSS in `web/css/components/`
- Dark + white only, monochrome palette, no colored accents
- Module-specific selectors use `.module-prefix-*` namespace
- Duplicate input/button patterns → extend in crud.css, override in module CSS

## How to Add a New Module
1. Create `web/modules/my-feature.js` with the module contract
2. Add `<script src="/modules/my-feature.js"></script>` to index.html
3. Register in hub.js `HUB_CATEGORIES` or settings.js `TABS`
4. Create CSS in `web/css/components/my-feature.css`, import in style.css
5. Update this file
