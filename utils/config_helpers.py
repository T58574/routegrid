"""Unified configuration helpers.

Provides a single resolve_env_vars() function used by all config loaders
(models.yaml, mcp_servers.yaml, etc.) instead of ad-hoc implementations.
"""

import logging
import os
import re
from typing import Any

logger = logging.getLogger(__name__)

# Matches ${VAR_NAME} and {VAR_NAME} patterns
_ENV_VAR_PATTERN = re.compile(r"\$?\{(\w+)\}")


def resolve_env_vars(value: str, warn_on_empty: bool = True, context: str = "") -> str:
    """Replace ${VAR} and {VAR} placeholders with environment variable values.

    Supports both ${VAR} (shell-style) and {VAR} (Python format_map style).

    Args:
        value: String potentially containing variable references.
        warn_on_empty: Log a warning if a referenced var is empty/missing.
        context: Optional context string for log messages (e.g. "mcp_servers.yaml").

    Returns:
        String with all variable references resolved.
    """
    def replacer(match: re.Match) -> str:
        var_name = match.group(1)
        val = os.environ.get(var_name, "")
        if not val and warn_on_empty:
            ctx = f" (in {context})" if context else ""
            logger.warning(f"Environment variable '{var_name}' is empty or not set{ctx}")
        return val

    return _ENV_VAR_PATTERN.sub(replacer, value)


def resolve_env_vars_in_dict(d: dict[str, Any], context: str = "") -> dict[str, Any]:
    """Recursively resolve env vars in all string values of a dict.

    Non-string values are left unchanged. Nested dicts are processed recursively.

    Args:
        d: Dictionary to process.
        context: Optional context for warning messages.

    Returns:
        New dictionary with resolved values.
    """
    resolved = {}
    for key, value in d.items():
        if isinstance(value, str):
            resolved[key] = resolve_env_vars(value, context=context)
        elif isinstance(value, dict):
            resolved[key] = resolve_env_vars_in_dict(value, context=context)
        elif isinstance(value, list):
            resolved[key] = [
                resolve_env_vars(item, context=context) if isinstance(item, str) else item
                for item in value
            ]
        else:
            resolved[key] = value
    return resolved


def check_config_version(data: dict, expected: int, filename: str) -> bool:
    """Check that a config file has the expected version.

    Args:
        data: Parsed YAML/JSON data.
        expected: Expected version number.
        filename: Config filename for error messages.

    Returns:
        True if version matches or is absent (backward compatible).
    """
    version = data.get("version")
    if version is None:
        logger.info(f"{filename}: no version field (assuming compatible)")
        return True
    if version != expected:
        logger.warning(
            f"{filename}: version mismatch — expected {expected}, got {version}. "
            f"Config may be incompatible with this NEXUS version."
        )
        return False
    return True
