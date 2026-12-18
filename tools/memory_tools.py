"""Memory tools — core memory and fact store LLM access."""

import asyncio
import logging

logger = logging.getLogger(__name__)

_core_memory = None
_fact_store = None
_memory_manager = None
_context_ref = None


def set_memory_refs(core_memory, fact_store, memory_manager) -> None:
    global _core_memory, _fact_store, _memory_manager
    _core_memory = core_memory
    _fact_store = fact_store
    _memory_manager = memory_manager


def set_context_ref(context) -> None:
    global _context_ref
    _context_ref = context


def _trigger_context_refresh() -> None:
    if _context_ref and hasattr(_context_ref, "refresh_core_memory") and _core_memory:
        task = asyncio.create_task(_context_ref.refresh_core_memory(_core_memory))
        task.add_done_callback(lambda t: t.exception() if not t.cancelled() and t.exception() else None)


async def memory(action: str, section: str = "", key: str = "", value: str = "", query: str = "") -> str:
    if action == "remember":
        if not _core_memory:
            return "Core memory not initialized."
        if not section or not key or not value:
            return "remember requires section, key, and value."
        # Limit key/value length to prevent bloat
        key = key[:200]
        value = value[:1000]
        result = await _core_memory.upsert(section, key, value, source="agent_inferred")
        _trigger_context_refresh()
        return result

    if action == "forget":
        if not _core_memory:
            return "Core memory not initialized."
        if not section or not key:
            return "forget requires section and key."
        result = await _core_memory.delete(section, key)
        _trigger_context_refresh()
        return result

    if action == "search":
        if not query:
            return "search requires a query."
        results = []
        if _fact_store:
            try:
                facts = await _fact_store.search_facts(query, limit=5)
                for f in facts:
                    results.append(f"[fact] {f['subject']} {f['predicate']} {f['object']}")
            except Exception as e:
                logger.debug(f"Fact search error: {e}")
        if _memory_manager:
            try:
                memories = await _memory_manager.search_memories(query, limit=5)
                for m in memories:
                    results.append(f"[memory:{m.get('category', 'general')}] {m['content']}")
            except Exception as e:
                logger.debug(f"Memory search error: {e}")
        if not results:
            return "No results found."
        return "\n".join(results)

    if action == "list":
        if not _core_memory:
            return "Core memory not initialized."
        if not section:
            return "list requires section."
        entries = await _core_memory.get_section(section)
        if not entries:
            return f"Section '{section}' is empty."
        lines = [f"[{section}]"]
        for e in entries:
            pin = " (pinned)" if e.get("pinned") else ""
            lines.append(f"- {e['key']}: {e['value']}{pin}")
        return "\n".join(lines)

    if action == "list_all":
        if not _core_memory:
            return "Core memory not initialized."
        all_sections = await _core_memory.get_all()
        lines = []
        for sec, entries in all_sections.items():
            if not entries:
                continue
            lines.append(f"[{sec}]")
            for e in entries:
                pin = " (pinned)" if e.get("pinned") else ""
                lines.append(f"- {e['key']}: {e['value']}{pin}")
        return "\n".join(lines) if lines else "Core memory is empty."

    if action == "pin":
        if not _core_memory:
            return "Core memory not initialized."
        if not section or not key:
            return "pin requires section and key."
        result = await _core_memory.pin(section, key, True)
        _trigger_context_refresh()
        return result

    return f"Unknown action '{action}'. Use: remember, forget, search, list, list_all, pin."


def get_tool_definitions() -> list[dict]:
    return [
        {
            "name": "memory",
            "description": (
                "Manage your persistent memory. Use this to remember important facts about the user, "
                "update your own persona notes, or search past knowledge.\n"
                "Actions:\n"
                "- remember: Store a fact (section + key + value). Sections: user_profile, agent_persona, current_goals\n"
                "- forget: Remove a memory entry (section + key)\n"
                "- search: Search all memories and facts (query)\n"
                "- list: List entries in a section (section)\n"
                "- list_all: Show full core memory\n"
                "- pin: Pin a memory so it never decays (section + key)"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["remember", "forget", "search", "list", "list_all", "pin"],
                    },
                    "section": {
                        "type": "string",
                        "enum": ["user_profile", "agent_persona", "current_goals"],
                        "description": "Core memory section (for remember/forget/list/pin)",
                    },
                    "key": {"type": "string", "description": "Memory key identifier"},
                    "value": {"type": "string", "description": "Value to remember"},
                    "query": {"type": "string", "description": "Search query (for search action)"},
                },
                "required": ["action"],
            },
            "func": memory,
        }
    ]
