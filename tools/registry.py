"""Tool registry — register, lookup, OpenAI schema generation, result caching."""

import logging
import time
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
        """Remove 'default' fields -- unsupported by Groq and Gemini."""
        cleaned = {k: v for k, v in schema.items() if k != "default"}
        if "properties" in cleaned:
            cleaned["properties"] = {
                k: Tool._strip_defaults(v) for k, v in cleaned["properties"].items()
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


# Core tools -- always sent to LLM
_CORE_TOOLS = {
    "web_search",
    "execute_shell",
    "read_file",
    "fetch_webpage",
    "fetch_webpage_jina",
    "notes",
    "reminders",
    "memory",
}

# Common aliases LLMs may use instead of the canonical tool name
_TOOL_ALIASES: dict[str, str] = {
    "search": "web_search",
    "google": "web_search",
    "browse": "fetch_webpage",
    "jina": "fetch_webpage_jina",
    "jina_reader": "fetch_webpage_jina",
    "shell": "execute_shell",
    "run": "execute_shell",
    "bash": "execute_shell",
    "read": "read_file",
    "write": "create_file",
}

# Tool groups -- enabled/disabled via web UI
_TOOL_GROUPS: dict[str, set[str]] = {
    "info": {"get_weather", "get_exchange_rate", "get_news"},
    "files": {
        "create_file",
        "create_folder",
        "delete_file",
        "delete_folder",
        "rename",
        "copy_file",
        "list_directory",
    },
    "windows": {"list_windows"},
    "pc": {
        "type_text",
        "press_key",
        "take_screenshot",
        "open_url",
        "get_clipboard",
        "set_clipboard",
        "system_command",
    },
    "code": {
        "edit_file",
        "list_project",
        "verify_code",
        "run_pipeline",
        "list_pipelines",
    },
    "factory": {"mcp_factory"},
    "ssh": {"ssh_setup"},
}

_GROUP_DESCRIPTIONS: dict[str, str] = {
    "info": "Погода, курсы валют, новости",
    "files": "Создание, удаление, копирование файлов и папок",
    "windows": "Список открытых окон",
    "pc": "Скриншоты, клавиатура, буфер обмена, URL",
    "code": "Редактирование кода, структура проекта",
    "factory": "Создание и деплой кастомных MCP серверов",
    "ssh": "Настройка SSH доступа к серверам",
}


# Read-only tools whose results can be cached (short TTL)
_CACHEABLE_TOOLS = {"read_file", "list_project", "list_directory"}
# Tools that invalidate the cache when called
_CACHE_INVALIDATING_TOOLS = {
    "edit_file",
    "create_file",
    "delete_file",
    "create_folder",
    "delete_folder",
    "rename",
    "copy_file",
}
_TOOL_CACHE_TTL = 10.0  # seconds


class ToolRegistry:
    """Registry for all tools available to the LLM."""

    def __init__(self):
        self._tools: dict[str, Tool] = {}
        self._enabled_groups: set[str] = set(_TOOL_GROUPS.keys())
        self._mcp_groups: dict[str, set[str]] = {}
        self._mcp_group_descriptions: dict[str, str] = {}
        self._result_cache: dict[
            str, tuple[str, float]
        ] = {}  # key -> (result, timestamp)

    def register(
        self,
        name: str,
        description: str,
        parameters: dict,
        func: ToolFunc,
    ) -> None:
        self._tools[name] = Tool(name, description, parameters, func)
        logger.debug(f"Registered tool: {name}")

    def register_mcp_group(
        self, group_name: str, tool_names: list[str], description: str
    ) -> None:
        is_new = group_name not in self._mcp_groups
        self._mcp_groups[group_name] = set(tool_names)
        self._mcp_group_descriptions[group_name] = description
        if is_new:
            self._enabled_groups.add(group_name)
        logger.info(f"Registered MCP group '{group_name}' with {len(tool_names)} tools")

    def unregister_mcp_group(self, group_name: str) -> None:
        tool_names = self._mcp_groups.pop(group_name, set())
        self._mcp_group_descriptions.pop(group_name, None)
        self._enabled_groups.discard(group_name)
        for tn in tool_names:
            self._tools.pop(tn, None)
        logger.info(f"Unregistered MCP group '{group_name}'")

    def get_openai_schema(self, user_message: str = "") -> list[dict]:
        """Return tool schemas based on enabled groups.

        Core tools always included. Group tools included if group is enabled.
        """
        active_tools = set(_CORE_TOOLS)

        for group in self._enabled_groups:
            if group in _TOOL_GROUPS:
                active_tools |= _TOOL_GROUPS[group]
            if group in self._mcp_groups:
                active_tools |= self._mcp_groups[group]

        return [
            tool.to_openai_schema()
            for name, tool in self._tools.items()
            if name in active_tools
        ]

    def set_group_enabled(self, group: str, enabled: bool) -> bool:
        """Enable/disable a tool group. Returns True if group exists."""
        if group not in _TOOL_GROUPS and group not in self._mcp_groups:
            return False
        if enabled:
            self._enabled_groups.add(group)
        else:
            self._enabled_groups.discard(group)
        return True

    def get_groups_info(self) -> list[dict]:
        """Return info about all tool groups for the web UI."""
        groups = []
        for group, tool_names in _TOOL_GROUPS.items():
            tools_detail = []
            for tn in sorted(tool_names):
                tool = self._tools.get(tn)
                if tool:
                    tools_detail.append({"name": tn, "description": tool.description})
            groups.append(
                {
                    "name": group,
                    "description": _GROUP_DESCRIPTIONS.get(group, ""),
                    "enabled": group in self._enabled_groups,
                    "tools": tools_detail,
                }
            )
        for group, tool_names in self._mcp_groups.items():
            tools_detail = []
            for tn in sorted(tool_names):
                tool = self._tools.get(tn)
                if tool:
                    tools_detail.append({"name": tn, "description": tool.description})
            groups.append(
                {
                    "name": group,
                    "description": self._mcp_group_descriptions.get(group, ""),
                    "enabled": group in self._enabled_groups,
                    "tools": tools_detail,
                    "is_mcp": True,
                }
            )
        return groups

    def get_core_tools_info(self) -> list[dict]:
        """Return info about core (always-on) tools."""
        result = []
        for tn in sorted(_CORE_TOOLS):
            tool = self._tools.get(tn)
            if tool:
                result.append({"name": tn, "description": tool.description})
        return result

    async def execute(self, name: str, args: dict) -> str:
        tool = self._tools.get(name)
        if not tool:
            resolved = _TOOL_ALIASES.get(name)
            if resolved:
                tool = self._tools.get(resolved)
                name = resolved
                logger.info("Tool alias resolved: '%s' -> '%s'", args, resolved)
        if not tool:
            logger.warning("Unknown tool requested: '%s'", name)
            return f"Error: Unknown tool '{name}'"

        if not isinstance(args, dict):
            args = {}

        # Invalidate cache on write operations
        if name in _CACHE_INVALIDATING_TOOLS:
            self._result_cache.clear()

        # Check cache for read-only tools
        if name in _CACHEABLE_TOOLS:
            cache_key = f"{name}:{sorted(args.items())}"
            cached = self._result_cache.get(cache_key)
            if cached:
                result, ts = cached
                if time.monotonic() - ts < _TOOL_CACHE_TTL:
                    logger.debug("Tool cache hit: %s", name)
                    return result

        try:
            result = await tool.func(**args)
        except Exception as e:
            logger.error(f"Tool {name} failed: {e}")
            return f"Error executing {name}: {e}"

        # Cache cacheable results
        if name in _CACHEABLE_TOOLS and not result.startswith("Error"):
            cache_key = f"{name}:{sorted(args.items())}"
            self._result_cache[cache_key] = (result, time.monotonic())
            # Evict old entries
            if len(self._result_cache) > 50:
                cutoff = time.monotonic() - _TOOL_CACHE_TTL
                self._result_cache = {
                    k: v for k, v in self._result_cache.items() if v[1] > cutoff
                }

        return result

    def list_tools(self) -> list[str]:
        """Return list of registered tool names."""
        return list(self._tools.keys())

    def register_all_tools(self) -> None:
        """Import all tool modules and register their tools."""
        from tools import (
            pc_control,
            web_search,
            file_management,
            window_management,
            web_reader,
            weather,
            currency,
            shell,
            notes,
            reminders,
            factory_tools,
            ssh_setup,
            verify,
            pipeline_tool,
            memory_tools,
        )

        modules = [
            pc_control,
            web_search,
            file_management,
            window_management,
            web_reader,
            weather,
            currency,
            shell,
            notes,
            reminders,
            factory_tools,
            ssh_setup,
            verify,
            pipeline_tool,
            memory_tools,
            # NOTE: poe_intel tools NOT loaded here — isolated via /api/poe/chat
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
