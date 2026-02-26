import logging
from typing import Callable, Awaitable

logger = logging.getLogger(__name__)

# Type for async tool functions
ToolFunc = Callable[..., Awaitable[str]]


class Tool:
    """A registered tool that can be called by the LLM."""

    def __init__(
        self,
        name: str,
        description: str,
        parameters: dict,
        func: ToolFunc,
    ):
        self.name = name
        self.description = description
        self.parameters = parameters
        self.func = func

    @staticmethod
    def _strip_defaults(schema: dict) -> dict:
        """Remove 'default' fields — unsupported by Groq and Gemini."""
        cleaned = {k: v for k, v in schema.items() if k != "default"}
        if "properties" in cleaned:
            cleaned["properties"] = {
                k: Tool._strip_defaults(v)
                for k, v in cleaned["properties"].items()
            }
        return cleaned

    def to_openai_schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self._strip_defaults(self.parameters),
            },
        }


# Core tools — always sent in normal mode (small, universal)
_CORE_TOOLS = {
    "web_search", "execute_python", "get_system_info",
    "open_application", "close_application", "list_running_apps",
    "get_weather", "get_exchange_rate", "get_news",
    "create_note", "list_notes", "toggle_note", "delete_note",
    "create_reminder", "list_reminders", "delete_reminder",
    "fetch_webpage", "read_file",
}

# Tool groups — activated by keywords in user message
_TOOL_GROUPS: dict[str, set[str]] = {
    "files": {
        "create_file", "create_folder", "delete_file", "delete_folder",
        "rename", "copy_file", "list_directory",
    },
    "windows": {
        "list_windows", "focus_window", "minimize_window",
        "maximize_window", "close_window", "move_window",
    },
    "volume": {"set_volume", "get_volume", "set_mute"},
    "pc": {
        "type_text", "press_key", "take_screenshot",
        "open_url", "get_clipboard", "set_clipboard", "system_command",
    },
    "media": {"media_control"},
    "shell": {"execute_shell"},
    "git": {"git_command"},
    "apps": {"list_applications", "search_application"},
    "symbiont": {"manage_monitor", "get_my_habits", "set_briefing_preference"},
    "feeds": {"manage_feed", "check_feed_now"},
}

# Keywords that activate tool groups
_GROUP_KEYWORDS: dict[str, list[str]] = {
    "files": ["создай файл", "создай папку", "удали файл", "удали папку", "файл", "папк", "копир", "переименуй", "содержимое", "file", "folder", "directory", "delete file", "delete folder", "copy", "rename"],
    "windows": ["окно", "окна", "сверни", "разверни", "перемести", "window", "minimize", "maximize", "focus"],
    "volume": ["громкость", "звук", "тише", "громче", "mute", "volume", "звука"],
    "pc": ["скриншот", "клавиш", "напечатай", "набери", "буфер", "clipboard", "screenshot", "type", "key", "блокируй", "lock", "sleep"],
    "media": ["музык", "плей", "пауз", "следующ", "предыдущ", "трек", "play", "pause", "next track", "previous track", "media"],
    "shell": ["выполни команду", "запусти команду", "terminal", "cmd", "powershell", "shell"],
    "git": ["git", "коммит", "commit", "push", "pull", "branch", "diff", "репозитор"],
    "apps": ["приложени", "программ", "установлен", "application", "installed", "app"],
    "symbiont": ["монитор", "привычк", "брифинг", "monitor", "habit", "briefing", "настрой мониторинг", "слежение"],
    "feeds": ["feed", "фид", "контент", "content", "reddit", "news", "новости", "rss", "nasa", "hacker", "arxiv"],
}


class ToolRegistry:
    """Registry for all tools available to the LLM."""

    def __init__(self):
        self._tools: dict[str, Tool] = {}

    def register(
        self,
        name: str,
        description: str,
        parameters: dict,
        func: ToolFunc,
    ) -> None:
        self._tools[name] = Tool(name, description, parameters, func)
        logger.debug(f"Registered tool: {name}")

    def get_openai_schema(self, user_message: str = "") -> list[dict]:
        """Return tool schemas, filtered by relevance to save tokens.

        Without user_message: returns ALL tools (for providers with large context).
        With user_message: returns core tools + relevant groups (~15-25 tools instead of 45).
        """
        if not user_message:
            return [tool.to_openai_schema() for tool in self._tools.values()]

        # Start with core tools
        active_tools = set(_CORE_TOOLS)

        # Activate groups based on keywords in user message
        msg_lower = user_message.lower()
        for group, keywords in _GROUP_KEYWORDS.items():
            if any(kw in msg_lower for kw in keywords):
                active_tools |= _TOOL_GROUPS[group]

        return [
            tool.to_openai_schema()
            for name, tool in self._tools.items()
            if name in active_tools
        ]

    async def execute(self, name: str, args: dict) -> str:
        tool = self._tools.get(name)
        if not tool:
            return f"Error: Unknown tool '{name}'"
        try:
            if not isinstance(args, dict):
                args = {}
            return await tool.func(**args)
        except Exception as e:
            logger.error(f"Tool {name} failed: {e}")
            return f"Error executing {name}: {e}"

    def list_tools(self) -> list[str]:
        """Return list of registered tool names."""
        return list(self._tools.keys())

    def register_all_tools(self) -> None:
        """Import all tool modules and register their tools."""
        from tools import (
            pc_control, web_search, code_exec, system_info,
            file_management, window_management, volume_control,
            web_reader, weather, currency, news, shell, git_tools,
            notes, reminders, symbiont_tools, feed_tools,
        )

        modules = [
            pc_control, web_search, code_exec, system_info,
            file_management, window_management, volume_control,
            web_reader, weather, currency, news, shell, git_tools,
            notes, reminders, symbiont_tools, feed_tools,
        ]
        for module in modules:
            if hasattr(module, "get_tool_definitions"):
                for defn in module.get_tool_definitions():
                    self.register(
                        name=defn["name"],
                        description=defn["description"],
                        parameters=defn["parameters"],
                        func=defn["func"],
                    )

        logger.info(f"Registered {len(self._tools)} tools total")
