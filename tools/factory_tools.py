"""MCP Factory tool — create and deploy custom MCP servers from NEXUS."""

import logging

from mcp_factory.builder import (
    create_server,
    deploy_server,
    get_server_requirements,
    list_servers,
    redeploy_server,
    remove_server,
    update_server_requirements,
    validate_server,
)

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
    requirements: str = "",
) -> str:
    """Unified MCP factory dispatcher."""
    if action == "create":
        if not name:
            return "Error: 'name' required for create"
        if not description:
            return "Error: 'description' required for create"
        if not tools:
            return "Error: 'tools' required — comma-separated function names (e.g. 'add_item,list_items,search')"
        return await create_server(name, description, tools, requirements_csv=requirements)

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
        result = await validate_server(name, runtime=True)
        # Format dict result as human-readable string for LLM tool output
        lines = [result["message"]]
        if result.get("steps"):
            for step in result["steps"]:
                icon = "[OK]" if step["ok"] else "[FAIL]"
                lines.append(f"  {icon} {step['name']}: {step['detail']}")
        return "\n".join(lines)

    if action == "redeploy":
        if not name:
            return "Error: 'name' required for redeploy"
        return await redeploy_server(name, _mcp_manager)

    if action == "requirements":
        if not name:
            return "Error: 'name' required for requirements"
        if requirements:
            return update_server_requirements(
                name, [r.strip() for r in requirements.split(",") if r.strip()]
            )
        else:
            reqs = get_server_requirements(name)
            if reqs:
                return f"Requirements for '{name}': {', '.join(reqs)}"
            return f"No requirements for '{name}'."

    return f"Unknown action '{action}'. Use: create, list, deploy, remove, validate, redeploy, requirements"


def get_tool_definitions() -> list[dict]:
    return [
        {
            "name": "mcp_factory",
            "description": (
                "Create and deploy custom MCP servers for NEXUS. Actions:\n"
                "- create: Scaffold a new server (requires name, description, tools as comma-separated snake_case names). "
                "Optionally specify pip requirements.\n"
                "- list: Show all custom servers and their status\n"
                "- deploy: Connect a server to NEXUS (requires name). Automatically installs pip dependencies. "
                "Use after editing server.py\n"
                "- remove: Disconnect server from NEXUS, keeps files (requires name)\n"
                "- validate: Full validation — syntax, imports, and runtime test "
                "(starts server, sends tools/list, verifies response, shuts down). Requires name.\n"
                "- redeploy: Hot-reload a running server after code changes (requires name). "
                "Re-installs deps if changed.\n"
                "- requirements: View or update pip requirements for a server (requires name, "
                "optionally pass requirements to set them)"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["create", "list", "deploy", "remove", "validate", "redeploy", "requirements"],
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
                    "requirements": {
                        "type": "string",
                        "description": "Comma-separated pip package names (e.g. 'httpx,beautifulsoup4,pandas>=2.0'). "
                        "Used with 'create' or 'requirements' actions. Auto-detected from imports if omitted.",
                    },
                },
                "required": ["action"],
            },
            "func": mcp_factory,
        },
    ]
