import asyncio
import logging
import os
import shlex
import subprocess

logger = logging.getLogger(__name__)

MAX_OUTPUT_LENGTH = 4000
TIMEOUT = 15

# Read-only git sub-commands — safe to execute without confirmation
_READ_COMMANDS = {"status", "log", "diff", "branch", "show", "remote", "tag"}

# Read-only compound commands (first + second word)
_READ_COMPOUND = {"stash list", "stash show"}

# Write commands — require user confirmation
_WRITE_COMMANDS = {"commit", "push", "checkout", "merge", "reset", "rebase", "pull", "stash"}


def _get_git_action(command: str) -> tuple[str, str]:
    """Extract git sub-command. Returns (first_word, first_two_words)."""
    parts = command.strip().split()
    if not parts:
        return "", ""
    first = parts[0].lower()
    compound = f"{first} {parts[1].lower()}" if len(parts) > 1 else first
    return first, compound


def _is_read_only(command: str) -> bool:
    first, compound = _get_git_action(command)
    return first in _READ_COMMANDS or compound in _READ_COMPOUND


def _is_write(command: str) -> bool:
    first, compound = _get_git_action(command)
    # Compound read commands take priority (e.g. "stash list" is read, not write)
    if compound in _READ_COMPOUND:
        return False
    return first in _WRITE_COMMANDS


def _validate_repo_path(path: str) -> str | None:
    """Validate repo_path is a real directory. Returns error message or None."""
    if not os.path.isabs(path):
        return f"Path must be absolute: {path}"
    if not os.path.isdir(path):
        return f"Directory not found: {path}"
    git_dir = os.path.join(path, ".git")
    if not os.path.exists(git_dir):
        return f"Not a git repository: {path}"
    return None


async def git_command(repo_path: str, command: str, confirm: bool = False) -> str:
    """Execute a git command in a repository."""

    def _work() -> str:
        # Validate repo_path
        err = _validate_repo_path(repo_path)
        if err:
            return err

        first, compound = _get_git_action(command)

        if not first:
            return "No git command specified"

        # Block write commands without confirmation
        if _is_write(command) and not confirm:
            return (
                f"⚠️ Git command '{first}' modifies the repository.\n"
                "User confirmation required. Ask the user and call git_command again with confirm=true."
            )

        # Block unknown/dangerous commands
        if not _is_read_only(command) and not _is_write(command):
            all_read = sorted(_READ_COMMANDS | _READ_COMPOUND)
            return (
                f"Unknown git command '{first}'. "
                f"Available read: {', '.join(all_read)}. "
                f"Available write (with confirmation): {', '.join(sorted(_WRITE_COMMANDS))}."
            )

        # Use list form to avoid shell injection
        cmd_parts = ["git", "-C", repo_path] + shlex.split(command, posix=(os.name != "nt"))

        try:
            result = subprocess.run(
                cmd_parts,
                capture_output=True,
                text=True,
                timeout=TIMEOUT,
            )

            output = ""
            if result.stdout:
                output += result.stdout
            if result.stderr:
                # git often writes normal output to stderr (e.g. progress)
                if output:
                    output += "\n"
                output += result.stderr

            if not output.strip():
                output = "(no output)"

            if len(output) > MAX_OUTPUT_LENGTH:
                output = output[:MAX_OUTPUT_LENGTH] + "\n\n... (truncated)"

            return output

        except subprocess.TimeoutExpired:
            return f"Git command timed out ({TIMEOUT}s)"
        except Exception as e:
            return f"Git execution error: {e}"

    return await asyncio.to_thread(_work)


def get_tool_definitions() -> list[dict]:
    """Return tool definitions for registration."""
    return [
        {
            "name": "git_command",
            "description": (
                "Execute a git command in a repository. "
                "Read commands (status, log, diff, branch, show, remote, tag) run immediately. "
                "Write commands (commit, push, checkout, merge, reset, pull) require confirm=true. "
                "Examples: 'status', 'log --oneline -10', 'diff HEAD~1', 'branch -a'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "repo_path": {
                        "type": "string",
                        "description": "Absolute path to the git repository",
                    },
                    "command": {
                        "type": "string",
                        "description": "Git command without 'git' prefix (e.g. 'status', 'log --oneline -5')",
                    },
                    "confirm": {
                        "type": "boolean",
                        "description": "Set to true to confirm write operations (commit, push, etc.)",
                    },
                },
                "required": ["repo_path", "command"],
            },
            "func": git_command,
        },
    ]
