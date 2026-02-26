import asyncio
import logging
import re
import subprocess

logger = logging.getLogger(__name__)

MAX_OUTPUT_LENGTH = 4000
TIMEOUT = 30

# Dangerous command patterns — require explicit confirm=True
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
    r"\bcmd\s*/c\b",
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


def _is_dangerous(command: str) -> bool:
    return bool(_DANGEROUS_RE.search(command))


async def execute_shell(command: str, confirm: bool = False) -> str:
    """Execute a shell command."""

    def _work() -> str:
        if _is_dangerous(command) and not confirm:
            return (
                f"⚠️ Dangerous command: {command}\n"
                "User confirmation required. Ask the user and call execute_shell again with confirm=true."
            )

        try:
            result = subprocess.run(
                command,
                shell=True,
                capture_output=True,
                text=True,
                timeout=TIMEOUT,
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
                output = output[:MAX_OUTPUT_LENGTH] + "\n\n... (truncated)"

            if result.returncode != 0:
                output += f"\n\nExit code: {result.returncode}"

            return output

        except subprocess.TimeoutExpired:
            return f"Command timed out ({TIMEOUT}s): {command}"
        except Exception as e:
            return f"Command execution error: {e}"

    return await asyncio.to_thread(_work)


def get_tool_definitions() -> list[dict]:
    """Return tool definitions for registration."""
    return [
        {
            "name": "execute_shell",
            "description": (
                "Execute a shell command on Windows (cmd.exe). "
                "Returns stdout + stderr, limited to 4000 chars. Timeout: 30s. "
                "Dangerous commands (format, del /s, shutdown, etc.) require confirm=true. "
                "Without confirmation, dangerous commands return a warning instead of executing."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "Shell command to execute",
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
