"""MCP server installer — npm/pip package installation."""

import logging
import os
import re
import sys

import yaml

from .registry import MCPPackageInfo

logger = logging.getLogger(__name__)

CONFIG_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "mcp_servers.yaml")
ENV_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")

YAML_HEADER = """# MCP Server Configuration
# Each server provides additional tools accessible to NEXUS via Model Context Protocol.
#
# transport: stdio (local process) | http (remote endpoint)
# env: use ${VAR} to reference .env values
# enabled: toggle without removing config (default: true)
# tools_filter: optional whitelist of tool names (omit = all tools)

"""


def generate_server_config(pkg: MCPPackageInfo) -> dict:
    env = {v: f"${{{v}}}" for v in pkg.env_vars} if pkg.env_vars else {}

    if pkg.registry_type == "remote" or pkg.transport == "http":
        config: dict = {"transport": "http", "url": pkg.package_id, "enabled": True}
        if env:
            config["env"] = env
        return config

    if pkg.registry_type == "pypi":
        if sys.platform == "win32":
            config = {"transport": "stdio", "command": "cmd", "args": ["/c", "uvx", pkg.package_id], "enabled": True}
        else:
            config = {"transport": "stdio", "command": "uvx", "args": [pkg.package_id], "enabled": True}
    else:
        # npm
        if sys.platform == "win32":
            config = {"transport": "stdio", "command": "cmd", "args": ["/c", "npx", "-y", pkg.package_id], "enabled": True}
        else:
            config = {"transport": "stdio", "command": "npx", "args": ["-y", pkg.package_id], "enabled": True}

    if env:
        config["env"] = env
    return config


def add_server_to_yaml(name: str, config: dict) -> None:
    data = _load_yaml()
    data.setdefault("servers", {})[name] = config
    _write_yaml(data)
    logger.info(f"MCP installer: added server '{name}' to config")


def remove_server_from_yaml(name: str) -> bool:
    data = _load_yaml()
    servers = data.get("servers", {})
    if name not in servers:
        return False
    del servers[name]
    data["servers"] = servers
    _write_yaml(data)
    logger.info(f"MCP installer: removed server '{name}' from config")
    return True


def write_env_vars(values: dict[str, str]) -> None:
    existing_keys: set[str] = set()
    lines: list[str] = []

    if os.path.exists(ENV_PATH):
        with open(ENV_PATH, "r", encoding="utf-8") as f:
            lines = f.readlines()
        for line in lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                key = stripped.split("=", 1)[0].strip()
                existing_keys.add(key)

    new_lines = []
    for key, value in values.items():
        if key not in existing_keys:
            new_lines.append(f"{key}={value}\n")

    if not new_lines:
        return

    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"

    with open(ENV_PATH, "a", encoding="utf-8") as f:
        f.writelines(new_lines)

    logger.info(f"MCP installer: appended {len(new_lines)} env var(s) to .env")


def _sanitize_name(package_id: str) -> str:
    name = package_id
    # Strip @scope/ prefix
    name = re.sub(r"^@[^/]+/", "", name)
    # Strip common MCP suffixes/prefixes
    name = re.sub(r"[-_]?mcp[-_]?server[-_]?", "-", name, flags=re.IGNORECASE)
    name = re.sub(r"[-_]?mcp[-_]?", "-", name, flags=re.IGNORECASE)
    name = re.sub(r"server[-_]?mcp[-_]?", "", name, flags=re.IGNORECASE)
    # Replace non-alphanumeric (except - and _) with -
    name = re.sub(r"[^a-z0-9_-]", "-", name.lower())
    # Collapse multiple dashes/underscores
    name = re.sub(r"[-_]{2,}", "-", name)
    name = name.strip("-_")
    if not name:
        name = "mcp-server"
    return name


def _load_yaml() -> dict:
    if not os.path.exists(CONFIG_PATH):
        return {"servers": {}}
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data.get("servers"), dict):
        data["servers"] = {}
    return data


def _write_yaml(data: dict) -> None:
    content = yaml.dump(data, default_flow_style=False, allow_unicode=True, sort_keys=False)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        f.write(YAML_HEADER)
        f.write(content)
