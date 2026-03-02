# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**AI Orchestrator** — Chrome Extension (Manifest v3) for coordinating multiple AI chat interfaces (ChatGPT, Claude, Gemini, DeepSeek, Grok, Copilot, Poe, Perplexity, You.com) to work together on tasks. Russian-language UI.

Vanilla JS, no build step, no bundler, no npm. Load as unpacked extension in `chrome://extensions`.

## Architecture

Four files, three execution contexts connected via `chrome.runtime` message passing:

```
popup.js (UI in extension popup)
    ↕ chrome.runtime.sendMessage
background.js (service worker — orchestration engine)
    ↕ chrome.tabs.sendMessage
content.js (injected into each AI chat tab — one instance per agent)
```

**roles.js** — role/prompt library, loaded by popup.js via `<script>` tag.

### background.js — Core Engine

Central message router handling 20+ message types (`AGENT_READY`, `SEND_TASK`, `START_PIPELINE`, `START_ORCHESTRATION`, `START_LOOP`, etc.). Maintains all state in memory:

- `agents{}` — tabId-keyed map of connected AI agents with status/role/name
- `queue[]` — task queue dispatched by `pump()` → `dispatch()`
- `pipelines{}`, `orchestrations{}`, `agentLoops{}`, `chains{}` — execution session state
- `results[]` — circular buffer (max 200)

Key engines:
- **pump/dispatch** — task queue processor, sends `DO_TASK` to idle agents
- **autoRoute()** — parses agent responses for routing directives ("Передать:", "Поручить:"), fuzzy-matches agents by name/role
- **Pipeline engine** (`runPipeStep`) — sequential steps, each step's output feeds next step's input
- **Orchestration engine** — parallel fan-out to workers + synthesis by orchestrator agent
- **Agentic Loop** (`startLoopRound`) — sends planning prompt to a selected architect agent (via chat window), distributes sub-tasks to workers, iterates until done

No external API calls. All AI interactions go through browser chat windows.

### content.js — Agent Bridge

Injected into all supported AI platform URLs. Responsibilities:
1. Registers tab as agent via `AGENT_READY`
2. Receives `DO_TASK` → inserts text into chat input → clicks send → waits for response
3. Reports `AGENT_RESULT` back to background

**Text insertion** uses 3-method fallback: Clipboard API → native setter + React events → execCommand. Platform-specific CSS selectors defined in `ADAPTERS` object (~line 10).

Response detection: polls for stop-button disappearance + text stability (5 consecutive checks at 600ms intervals).

### popup.js — UI Controller

Renders agent cards, task queue, execution logs, and results across 4 mode tabs: Task (broadcast), Pipeline (sequential steps), Orchestration (parallel + synthesis), Agent Loop (architect-driven). ~1200 lines, event-delegated on panel containers.

### popup.html — Layout & Styles

All CSS is inline in `<style>`. Dark theme with CSS custom properties (`--bg-*`, `--accent-*`, `--text-*`). Fixed popup dimensions 840×660, expandable to fullscreen.

## Key Patterns

- **Message types** are string constants (e.g., `'SEND_TASK'`, `'AGENT_RESULT'`). No enum or constants file — search by string.
- **State is ephemeral** — background.js holds everything in memory. Only roles, agent metadata (custom name/role), and popup UI prefs persist via `chrome.storage.local`.
- **ID counters** — `tid` (tasks), `cid` (chains), `oid` (orchestrations), `pid` (pipelines), `lid` (loops) are simple incrementing integers in background.js.
- **Auto-routing** can chain agents — watch for potential infinite loops when agents reference each other.
- **`[коллеги]`** placeholder in role prompts gets replaced with active agent names at dispatch time.

## Supported Platforms (content script targets)

Defined in manifest.json `content_scripts.matches` and content.js `ADAPTERS`:
deepseek.com, chatgpt.com, claude.ai, gemini.google.com, grok.com, copilot.microsoft.com, poe.com, perplexity.ai, you.com

Adding a new platform requires: (1) URL pattern in manifest.json, (2) adapter entry in content.js `ADAPTERS` with selectors for input, send button, response element, and stop button.

## Development

No build tools. Edit files → reload extension in `chrome://extensions` (or Ctrl+R on extension card). Test by opening supported AI chat sites and using the popup UI.
