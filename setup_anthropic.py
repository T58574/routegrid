"""
Quick setup for Anthropic OAuth token in NEXUS.

Usage:
    python setup_anthropic.py

What it does:
    1. Runs `claude setup-token` to get OAuth token from your Claude subscription
    2. Saves token to .env as ANTHROPIC_API_KEY
    3. Tests the token with a simple API call
"""

import subprocess
import sys
import os
from pathlib import Path

ENV_PATH = Path(__file__).parent / ".env"
KEY_NAME = "ANTHROPIC_API_KEY"


def get_existing_key() -> str:
    """Read current ANTHROPIC_API_KEY from .env if exists."""
    if not ENV_PATH.exists():
        return ""
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith(f"{KEY_NAME}="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def save_to_env(token: str) -> None:
    """Save or update ANTHROPIC_API_KEY in .env file."""
    if not ENV_PATH.exists():
        ENV_PATH.write_text(f"{KEY_NAME}={token}\n", encoding="utf-8")
        return

    lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
    found = False
    for i, line in enumerate(lines):
        if line.strip().startswith(f"{KEY_NAME}="):
            lines[i] = f"{KEY_NAME}={token}"
            found = True
            break
    if not found:
        # Insert after other API keys or at the top after comments
        insert_idx = 0
        for i, line in enumerate(lines):
            if "API_KEY" in line or "TOKEN" in line:
                insert_idx = i + 1
        lines.insert(insert_idx, f"{KEY_NAME}={token}")

    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_token(token: str) -> bool:
    """Test the token with a minimal API call."""
    try:
        import anthropic
    except ImportError:
        print("[!] anthropic package not installed. Run: pip install anthropic>=0.40.0")
        return False

    print("\n[3/3] Testing token...")
    client = anthropic.Anthropic(api_key=token)
    try:
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=50,
            messages=[{"role": "user", "content": "Say 'NEXUS connected' in one line"}],
        )
        text = response.content[0].text if response.content else ""
        print(f"  Claude says: {text}")
        print(f"  Tokens used: {response.usage.input_tokens} in / {response.usage.output_tokens} out")
        return True
    except Exception as e:
        print(f"  [ERROR] {e}")
        return False


def run_setup_token() -> str | None:
    """Run `claude setup-token` and capture the token."""
    print("[1/3] Running 'claude setup-token'...")
    print("      This will open a browser for Claude login.\n")

    try:
        result = subprocess.run(
            ["claude", "setup-token"],
            capture_output=True,
            text=True,
            timeout=120,
        )
        output = result.stdout + result.stderr
        # Find token in output
        for line in output.splitlines():
            line = line.strip()
            if line.startswith("sk-ant-"):
                return line
        # If not found in output, it might be interactive
        print("  Could not auto-capture token from claude setup-token output.")
        return None
    except FileNotFoundError:
        print("  [!] 'claude' CLI not found. Make sure Claude Code is installed.")
        print("      Install: npm install -g @anthropic-ai/claude-code")
        return None
    except subprocess.TimeoutExpired:
        print("  [!] Timed out waiting for claude setup-token.")
        return None
    except Exception as e:
        print(f"  [!] Error: {e}")
        return None


def main():
    print("=" * 50)
    print("  NEXUS — Anthropic OAuth Setup")
    print("=" * 50)

    existing = get_existing_key()
    if existing:
        print(f"\nExisting key found: {existing[:20]}...")
        choice = input("Replace it? [y/N]: ").strip().lower()
        if choice != "y":
            print("Testing existing key...")
            if test_token(existing):
                print("\n[OK] Existing key works. No changes needed.")
            else:
                print("\n[!] Existing key failed. Run again and replace it.")
            return

    # Try auto-capture first
    token = run_setup_token()

    if not token:
        # Manual fallback
        print("\n[2/3] Paste your OAuth token manually.")
        print("      Run 'claude setup-token' in another terminal if needed.")
        print("      Token format: sk-ant-oat01-...\n")
        token = input("Token: ").strip()

    if not token:
        print("[!] No token provided. Exiting.")
        return

    if not token.startswith("sk-ant-"):
        print(f"[!] Warning: token doesn't start with 'sk-ant-'. Got: {token[:15]}...")
        choice = input("Save anyway? [y/N]: ").strip().lower()
        if choice != "y":
            return

    # Save
    print(f"\n[2/3] Saving to .env...")
    save_to_env(token)
    print(f"  Saved {KEY_NAME}={token[:20]}... to {ENV_PATH.name}")

    # Test
    if test_token(token):
        print("\n" + "=" * 50)
        print("  [OK] Setup complete!")
        print("  Restart NEXUS: python main.py")
        print("=" * 50)
    else:
        print("\n[!] Token saved but test failed.")
        print("    Check if the token is valid and try again.")


if __name__ == "__main__":
    main()
