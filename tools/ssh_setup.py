"""SSH setup tool — automated key generation and server config."""

import asyncio
import logging
import os
import subprocess

logger = logging.getLogger(__name__)

SCRIPT_PATH = os.environ.get("SSH_SETUP_SCRIPT", "scripts/auto_ssh_setup.py")
TIMEOUT = 120


async def ssh_setup(
    action: str,
    host: str,
    user: str,
    port: int = 22,
    password: str = "",
    key_type: str = "ed25519",
    git_name: str = "",
    git_email: str = "",
    dry_run: bool = False,
) -> str:
    """Run the auto_ssh_setup tool for SSH key deployment and server hardening."""

    valid_actions = {"setup-ssh", "setup-github", "setup-all", "harden"}
    if action not in valid_actions:
        return f"Error: invalid action '{action}'. Must be one of: {', '.join(sorted(valid_actions))}"

    def _run() -> str:
        cmd = ["python", SCRIPT_PATH, action, "--host", host, "--user", user, "--port", str(port)]

        if password:
            cmd += ["--password", password]
        if key_type != "ed25519":
            cmd += ["--key-type", key_type]

        if action in ("setup-github", "setup-all"):
            if git_name:
                cmd += ["--git-name", git_name]
            if git_email:
                cmd += ["--git-email", git_email]

        if action == "harden" and dry_run:
            cmd += ["--dry-run"]

        try:
            result = subprocess.run(
                cmd,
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

            if result.returncode != 0:
                output += f"\n\nExit code: {result.returncode}"

            return output

        except subprocess.TimeoutExpired:
            return f"SSH setup timed out ({TIMEOUT}s)"
        except Exception as e:
            return f"SSH setup error: {e}"

    return await asyncio.to_thread(_run)


def get_tool_definitions() -> list[dict]:
    return [
        {
            "name": "ssh_setup",
            "description": (
                "Set up SSH access to remote servers. Actions: "
                "setup-ssh (upload local SSH key to server), "
                "setup-github (generate GitHub SSH key on server), "
                "setup-all (SSH access + GitHub key in one go), "
                "harden (disable password auth on server). "
                "Uses the auto_ssh_setup toolkit. Never do manual ssh-keygen or ssh-copy-id."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["setup-ssh", "setup-github", "setup-all", "harden"],
                        "description": "What to do: setup-ssh, setup-github, setup-all, or harden",
                    },
                    "host": {
                        "type": "string",
                        "description": "Server IP or hostname",
                    },
                    "user": {
                        "type": "string",
                        "description": "SSH username",
                    },
                    "port": {
                        "type": "integer",
                        "description": "SSH port (default 22)",
                    },
                    "password": {
                        "type": "string",
                        "description": "SSH password for initial connection (optional, can be set via SSH_PASSWORD env var)",
                    },
                    "key_type": {
                        "type": "string",
                        "enum": ["ed25519", "rsa"],
                        "description": "Key type (default ed25519)",
                    },
                    "git_name": {
                        "type": "string",
                        "description": "git config user.name (for setup-github and setup-all)",
                    },
                    "git_email": {
                        "type": "string",
                        "description": "git config user.email (for setup-github and setup-all)",
                    },
                    "dry_run": {
                        "type": "boolean",
                        "description": "For harden only: show what would change without modifying",
                    },
                },
                "required": ["action", "host", "user"],
            },
            "func": ssh_setup,
        },
    ]
