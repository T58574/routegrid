import json
import logging

logger = logging.getLogger(__name__)

_engine = None


def set_engine_ref(engine) -> None:
    global _engine
    _engine = engine


async def manage_monitor(action: str, monitor_type: str, config: str = "") -> str:
    if not _engine:
        return "Symbiont engine not initialized."

    valid_actions = ("enable", "disable", "configure", "status")
    if action not in valid_actions:
        return f"Unknown action '{action}'. Use: {', '.join(valid_actions)}."

    if action == "status":
        return await _engine.get_monitor_status()

    valid_types = ("system", "crypto", "news", "all")
    if monitor_type not in valid_types:
        return f"Unknown monitor type '{monitor_type}'. Use: {', '.join(valid_types)}."

    targets = list(_engine.monitors.keys()) if monitor_type == "all" else [monitor_type]

    if action == "enable":
        for t in targets:
            await _engine.configure_monitor(t, enabled=True)
        return f"Monitor(s) {', '.join(targets)} enabled."

    if action == "disable":
        for t in targets:
            await _engine.configure_monitor(t, enabled=False)
        return f"Monitor(s) {', '.join(targets)} disabled."

    if action == "configure":
        if not config:
            return "config parameter required for 'configure' action."
        try:
            cfg = json.loads(config)
        except json.JSONDecodeError as e:
            return f"Invalid JSON config: {e}"
        await _engine.configure_monitor(monitor_type, config=cfg)
        return f"Monitor '{monitor_type}' configured."

    return "Unhandled action."


async def get_my_habits() -> str:
    if not _engine or not _engine.habit_tracker:
        return "Habit tracker not initialized."
    context = await _engine.habit_tracker.get_habits_context()
    return context or "No confirmed habits detected yet. Keep using NEXUS!"


async def set_briefing_preference(key: str, value: str) -> str:
    if not _engine or not _engine.briefing:
        return "Briefing not initialized."

    valid_keys = (
        "include_weather", "include_crypto", "include_news",
        "include_todos", "include_system", "briefing_time", "city",
    )
    if key not in valid_keys:
        return f"Unknown key '{key}'. Valid keys: {', '.join(valid_keys)}."

    await _engine.briefing.set_preference(key, value)
    return f"Briefing preference '{key}' set to '{value}'."


def get_tool_definitions() -> list[dict]:
    return [
        {
            "name": "manage_monitor",
            "description": (
                "Enable, disable, configure, or check status of background monitors. "
                "Monitors track system health, crypto prices, and news headlines. "
                "Use action='status' to see all monitors. "
                "Use action='configure' with a JSON config string to change settings."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["enable", "disable", "configure", "status"],
                        "description": "Action to perform on the monitor.",
                    },
                    "monitor_type": {
                        "type": "string",
                        "enum": ["system", "crypto", "news", "all"],
                        "description": "Which monitor to act on.",
                    },
                    "config": {
                        "type": "string",
                        "description": (
                            "JSON config string. Only used with action='configure'. "
                            "Crypto example: {\"coins\": [\"bitcoin\", \"ethereum\"], \"threshold_pct\": 3.0}. "
                            "News example: {\"keywords\": [\"AI\", \"technology\"]}."
                        ),
                    },
                },
                "required": ["action", "monitor_type"],
            },
            "func": manage_monitor,
        },
        {
            "name": "get_my_habits",
            "description": (
                "Show learned patterns about the user's behavior: when they are active, "
                "what topics they ask about most, and which tools are used frequently."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
            },
            "func": get_my_habits,
        },
        {
            "name": "set_briefing_preference",
            "description": (
                "Configure the morning briefing. Toggle sections on/off or set the city. "
                "Keys: include_weather, include_crypto, include_news, include_todos, include_system "
                "(values: 'true'/'false'); briefing_time (value: 'HH:MM'); city (value: city name)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {
                        "type": "string",
                        "enum": [
                            "include_weather", "include_crypto", "include_news",
                            "include_todos", "include_system", "briefing_time", "city",
                        ],
                        "description": "Setting name to change.",
                    },
                    "value": {
                        "type": "string",
                        "description": "New value for the setting.",
                    },
                },
                "required": ["key", "value"],
            },
            "func": set_briefing_preference,
        },
    ]
