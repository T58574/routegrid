"""MCP Factory tool — create and deploy custom MCP servers from NEXUS."""

import logging

from mcp_factory.builder import create_server, list_servers, deploy_server, remove_server, validate_server, redeploy_server

logger = logging.getLogger(__name__)

_mcp_manager = None


def set_mcp_manager_ref(manager):
    """Set reference to MCPManager for deploy/remove operations."""
    global _mcp_manager
    _mcp_manager = manager


async def mcp_factory(
    action: str,
    name: str = "",
    description: str = "",
    tools: str = "",
) -> str:
    """Unified MCP factory dispatcher."""
    if action == "create":
        if not name:
            return "Error: 'name' required for create"
        if not description:
            return "Error: 'description' required for create"
        if not tools:
            return "Error: 'tools' required — comma-separated function names (e.g. 'add_item,list_items,search')"
        return await create_server(name, description, tools)

    if action == "list":
        return list_servers()

    if action == "deploy":
        if not name:
            return "Error: 'name' required for deploy"
        return await deploy_server(name, _mcp_manager)

    if action == "remove":
        if not name:
            return "Error: 'name' required for remove"
        return await remove_server(name, _mcp_manager)

    if action == "validate":
        if not name:
            return "Error: 'name' required for validate"
        return await validate_server(name)

    if action == "redeploy":
        if not name:
            return "Error: 'name' required for redeploy"
        return await redeploy_server(name, _mcp_manager)

    return f"Unknown action '{action}'. Use: create, list, deploy, remove, validate, redeploy"


def get_tool_definitions() -> list[dict]:
    return [
        {
            "name": "mcp_factory",
            "description": (
                "Create and deploy custom MCP servers for NEXUS. Actions:\n"
                "- create: Scaffold a new server (requires name, description, tools as comma-separated snake_case names)\n"
                "- list: Show all custom servers and their status\n"
                "- deploy: Connect a server to NEXUS (requires name). Use after editing server.py\n"
                "- remove: Disconnect server from NEXUS, keeps files (requires name)\n"
                "- validate: Check server.py for syntax and import errors (requires name)\n"
                "- redeploy: Hot-reload a running server after code changes (requires name)"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["create", "list", "deploy", "remove", "validate", "redeploy"],
                        "description": "Action to perform",
                    },
                    "name": {
                        "type": "string",
                        "description": "Server name — lowercase, hyphens/underscores (e.g. 'sheets-crm', 'bookmarks')",
                    },
                    "description": {
                        "type": "string",
                        "description": "What the server does (for create)",
                    },
                    "tools": {
                        "type": "string",
                        "description": "Comma-separated tool names in snake_case (for create, e.g. 'add_bookmark,list_bookmarks,delete_bookmark')",
                    },
                },
                "required": ["action"],
            },
            "func": mcp_factory,
        },
    ]
