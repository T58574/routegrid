import logging

logger = logging.getLogger(__name__)

_content_manager = None


def set_content_manager(manager) -> None:
    global _content_manager
    _content_manager = manager


async def manage_feed(action: str, feed_name: str = "") -> str:
    if not _content_manager:
        return "Content feed manager not initialized."

    if action == "list" or action == "status":
        status = await _content_manager.get_feed_status()
        if not status:
            return "No feeds registered."
        lines = []
        for name, info in status.items():
            state = "enabled" if info["enabled"] else "disabled"
            count = info.get("items_count", 0)
            last = info.get("last_check") or "never"
            lines.append(f"{name}: {state}, {count} items, last check: {last}")
        return "\n".join(lines)

    if not feed_name:
        return "feed_name is required for this action."

    if action == "enable":
        return await _content_manager.toggle_feed(feed_name, True)
    elif action == "disable":
        return await _content_manager.toggle_feed(feed_name, False)
    else:
        return f"Unknown action '{action}'. Use: enable, disable, status, list."


async def check_feed_now(feed_name: str) -> str:
    if not _content_manager:
        return "Content feed manager not initialized."
    if not _content_manager.has_feed(feed_name):
        available = ", ".join(_content_manager.get_feeds().keys())
        return f"Feed '{feed_name}' not found. Available: {available}"
    try:
        await _content_manager.check_feed(feed_name)
        return f"Feed '{feed_name}' checked and content delivered."
    except Exception as e:
        logger.error(f"check_feed_now failed for '{feed_name}': {e}")
        return f"Failed to check feed '{feed_name}': {e}"


def get_tool_definitions() -> list[dict]:
    return [
        {
            "name": "manage_feed",
            "description": (
                "Enable, disable, or check status of content feeds. "
                "Feeds deliver content like Reddit posts, NASA photos, Hacker News, stoic quotes directly to Telegram. "
                "Use action='list' or 'status' to see all feeds. "
                "Use action='enable' or 'disable' with feed_name to toggle a feed."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["enable", "disable", "status", "list"],
                        "description": "Action to perform.",
                    },
                    "feed_name": {
                        "type": "string",
                        "description": (
                            "Feed name to act on. Available feeds: "
                            "reddit, hacker_news, nasa_apod, lichess_puzzle, stoic_quote, "
                            "google_news, naked_science, arxiv_ai, e1_ekb. "
                            "Not required for action='status' or 'list'."
                        ),
                    },
                },
                "required": ["action"],
            },
            "func": manage_feed,
        },
        {
            "name": "check_feed_now",
            "description": (
                "Immediately check a specific feed for new content and deliver it to Telegram. "
                "Useful for getting fresh content on demand without waiting for the scheduled interval."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "feed_name": {
                        "type": "string",
                        "description": "Feed name to check now.",
                    },
                },
                "required": ["feed_name"],
            },
            "func": check_feed_now,
        },
    ]
