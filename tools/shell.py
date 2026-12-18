"""Shell execution tool with output capture and timeout."""

import asyncio
import logging
import os
import re
import subprocess

logger = logging.getLogger(__name__)

MAX_OUTPUT_LENGTH = 8000
DEFAULT_TIMEOUT = 120

# Persistent working directory across calls
_cwd: str = os.path.expanduser("~")


def set_workspace(path: str) -> None:
    """Set working directory to workspace root when user switches project."""
    global _cwd
    if path and os.path.isdir(path):
        _cwd = os.path.normpath(path)
        logger.info(f"Shell cwd set to workspace: {_cwd}")


def get_cwd() -> str:
    """Return current working directory."""
    return _cwd

# Dangerous command patterns -- require explicit confirm=True
_DANGEROUS_PATTERNS = [
    r"\bformat\b",
    r"\bdel\s+/s\b",
    r"\brd\s+/s\b",
    r"\brmdir\s+/s\b",
    r"\bRemove-Item\b.*-Recurse",
    r"\bshutdown\b",
    r"\brestart\b",
    r"\bStop-Process\b",
    r"\bkill\b",
    r"\btaskkill\b.*(/F|/IM)",
    r"\breg\s+delete\b",
    r"\breg\s+add\b",
    r"\bnet\s+user\b",
    r"\bnet\s+stop\b",
    r"\bdiskpart\b",
    r"\bsfc\b",
    r"\bbcdedit\b",
    r"\bpowershell\b.*-[Ee]nc",
    r"\bpowershell\b.*-[Ee]ncodedCommand",
    r"\bwmic\b.*\bcall\b",
    r"\bwmic\b.*\bdelete\b",
    r"\bmklink\b",
    r"\bicacls\b",
    r"\btakeown\b",
    r"\bsc\s+(stop|delete|config)\b",
    r"\bdel\b.*(/[qfQ]|/[Ff])",
    r"\bwsl\b",
    r"\bcurl\b.*\|\s*(powershell|cmd)",
    r"\bInvoke-Expression\b",
    r"\biex\b",
    r"\bDownloadString\b",
    r"\bNet\.WebClient\b",
    r"\b(Start-Process|Start-Job)\b",
    r"\bcertutil\b",
    r"\bmshta\b",
    r"\bregsvr32\b",
    r"\brundll32\b",
    r"\bbitsadmin\b",
]

_DANGEROUS_RE = re.compile("|".join(_DANGEROUS_PATTERNS), re.IGNORECASE)


def _normalize_cmd(cmd: str) -> str:
    """Remove Windows caret escapes and normalize for pattern matching."""
    return cmd.replace("^", "")


def _is_dangerous(command: str) -> bool:
    """Check if any part of a chained command is dangerous."""
    # Split on shell chain operators to check each part independently
    parts = re.split(r"\s*(?:&&|\|\||[&|;])\s*", command)
    normalized = _normalize_cmd(command)
    # Check the full normalized command
    if _DANGEROUS_RE.search(normalized):
        return True
    # Check each part individually
    for part in parts:
        part_clean = _normalize_cmd(part.strip())
        if part_clean and _DANGEROUS_RE.search(part_clean):
            return True
    return False


async def execute_shell(
    command: str,
    cwd: str = "",
    timeout: int = 0,
    confirm: bool = False,
) -> str:
    """Execute a shell command. Primary tool for interacting with the system."""
    global _cwd

    def _work() -> str:
        global _cwd

        if _is_dangerous(command) and not confirm:
            return (
                f"DANGEROUS COMMAND DETECTED: {command}\n"
                "User confirmation required. Ask the user, then call again with confirm=true."
            )

        # Resolve working directory
        work_dir = cwd if cwd else _cwd
        if not os.path.isdir(work_dir):
            work_dir = os.path.expanduser("~")

        cmd_timeout = timeout if timeout > 0 else DEFAULT_TIMEOUT

        try:
            result = subprocess.run(
                command,
                shell=True,
                capture_output=True,
                text=True,
                timeout=cmd_timeout,
                cwd=work_dir,
            )

            output = ""
            if result.stdout:
                output += result.stdout
            if result.stderr:
                if output:
                    output += "\n--- STDERR ---\n"
                output += result.stderr

            if not output.strip():
                output = "(no output)"

            if len(output) > MAX_OUTPUT_LENGTH:
                output = output[:MAX_OUTPUT_LENGTH] + f"\n\n... (truncated, showing {MAX_OUTPUT_LENGTH}/{len(output)} chars)"

            if result.returncode != 0:
                output += f"\n\nExit code: {result.returncode}"

            # Track cd commands to persist working directory
            cd_match = re.match(r"^\s*cd\s+(.+)", command.strip())
            if cd_match and result.returncode == 0:
                new_dir = cd_match.group(1).strip().strip('"').strip("'")
                resolved = os.path.normpath(os.path.join(work_dir, new_dir))
                if os.path.isdir(resolved):
                    _cwd = resolved

            return output

        except subprocess.TimeoutExpired:
            return f"Command timed out ({cmd_timeout}s): {command}"
        except Exception as e:
            return f"Command execution error: {e}"

    return await asyncio.to_thread(_work)


def get_tool_definitions() -> list[dict]:
    """Return tool definitions for registration."""
    return [
        {
            "name": "execute_shell",
            "description": (
                "Execute a shell command on Windows. This is the primary tool for system interaction. "
                "Returns stdout + stderr. Default timeout: 120s. "
                "Working directory persists between calls (use 'cd' to navigate). "
                "Dangerous commands (format, del /s, shutdown, registry edits, etc.) require confirm=true. "
                "Use this for: running programs, file operations, system commands, package management, "
                "checking processes, network diagnostics, and anything else that needs shell access."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Shell command to execute",
                    },
                    "cwd": {
                        "type": "string",
                        "description": "Working directory override (optional, defaults to persistent cwd)",
                    },
                    "timeout": {
                        "type": "integer",
                        "description": "Custom timeout in seconds (optional, default 120)",
                    },
                    "confirm": {
                        "type": "boolean",
                        "description": "Set to true to confirm execution of dangerous commands",
                    },
                },
                "required": ["command"],
            },
            "func": execute_shell,
        },
    ]
