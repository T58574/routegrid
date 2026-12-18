"""Interactive setup commands for NEXUS (provider keys, etc.)."""

from pathlib import Path

from rich.panel import Panel

from cli.console import console

ENV_PATH = Path(__file__).parent.parent / ".env"


def _read_env_key(key: str) -> str:
    if not ENV_PATH.exists():
        return ""
    for line in ENV_PATH.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith(f"{key}="):
            return stripped.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def _write_env_key(key: str, value: str) -> None:
    if not ENV_PATH.exists():
        ENV_PATH.write_text(f"{key}={value}\n", encoding="utf-8")
        return

    lines = ENV_PATH.read_text(encoding="utf-8").splitlines()
    found = False
    for i, line in enumerate(lines):
        if line.strip().startswith(f"{key}="):
            lines[i] = f"{key}={value}"
            found = True
            break
    if not found:
        insert_idx = 0
        for i, line in enumerate(lines):
            if "API_KEY" in line or "TOKEN" in line:
                insert_idx = i + 1
        lines.insert(insert_idx, f"{key}={value}")

    ENV_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _test_anthropic_key(token: str) -> bool:
    try:
        import anthropic
    except ImportError:
        console.print("  [error]anthropic package not installed.[/error] Run: [bold]pip install anthropic[/bold]")
        return False

    console.print("  Testing key...", style="dim")
    client = anthropic.Anthropic(api_key=token)
    try:
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=50,
            messages=[{"role": "user", "content": "Say 'NEXUS connected' in one line"}],
        )
        text = resp.content[0].text if resp.content else ""
        console.print(f"  Claude: [bold]{text}[/bold]")
        console.print(f"  Tokens: {resp.usage.input_tokens} in / {resp.usage.output_tokens} out", style="dim")
        return True
    except Exception as e:
        console.print(f"  [error]Failed: {e}[/error]")
        return False


def setup_anthropic() -> None:
    """Interactive Anthropic API key setup."""
    console.print(Panel(
        "[bold cyan]Anthropic Claude Setup[/bold cyan]\n"
        "[dim]API key from console.anthropic.com[/dim]",
        border_style="cyan",
    ))

    existing = _read_env_key("ANTHROPIC_API_KEY")
    if existing:
        preview = existing[:20] + "..." if len(existing) > 20 else existing
        console.print(f"\n  Existing key: [bold]{preview}[/bold]")
        choice = console.input("  Replace? [dim]\\[y/N][/dim] ").strip().lower()
        if choice != "y":
            if _test_anthropic_key(existing):
                console.print("\n  [success]Key works. No changes needed.[/success]")
            else:
                console.print("\n  [warning]Key failed. Run setup again to replace.[/warning]")
            return

    console.print("\n  Get key: [bold]console.anthropic.com → Settings → API Keys[/bold]", style="dim")
    console.print("  Format: [bold]sk-ant-api03-...[/bold]\n", style="dim")
    token = console.input("  API Key: ").strip()

    if not token:
        console.print("\n  [error]No key provided.[/error]")
        return

    if not token.startswith("sk-ant-"):
        console.print(f"\n  [warning]Key doesn't start with 'sk-ant-': {token[:15]}...[/warning]")
        choice = console.input("  Save anyway? [dim]\\[y/N][/dim] ").strip().lower()
        if choice != "y":
            return

    _write_env_key("ANTHROPIC_API_KEY", token)
    preview = token[:20] + "..."
    console.print(f"\n  [success]✓[/success] Saved to .env: [bold]{preview}[/bold]")

    if _test_anthropic_key(token):
        console.print(Panel(
            "[success]Setup complete![/success]\n"
            "Restart NEXUS: [bold]python main.py[/bold]",
            border_style="green",
        ))
    else:
        console.print("\n  [warning]Key saved but test failed. Check if it's valid.[/warning]")


def setup_github() -> None:
    """Interactive GitHub CLI authentication setup."""
    console.print(Panel(
        "[bold cyan]GitHub CLI Setup[/bold cyan]\n"
        "[dim]OAuth authentication via gh auth login[/dim]",
        border_style="cyan",
    ))

    try:
        import subprocess
        result = subprocess.run(
            ["gh", "auth", "status"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0:
            console.print("\n  [success]✓ GitHub CLI authenticated[/success]")
            console.print(f"  Status: {result.stdout.strip()}")
            return
    except Exception:
        pass

    console.print("\n  GitHub CLI is not authenticated or not installed.\n", style="dim")
    console.print("  Install GitHub CLI: [bold]https://cli.github.com[/bold]")
    console.print("  Then authenticate: [bold]gh auth login[/bold]\n")

    choice = console.input("  Open GitHub CLI setup instructions? [dim]\\[y/N][/dim] ").strip().lower()
    if choice == "y":
        console.print("\n  [dim]Install and authenticate:[/dim]")
        console.print("    1. Visit https://cli.github.com")
        console.print("    2. Install for your OS")
        console.print("    3. Run: [bold]gh auth login[/bold]")
        console.print("    4. Choose 'GitHub.com' → 'HTTPS' → 'Y' for git credential → 'Paste authentication token' OR 'Authorize via web'")
        console.print("\n  [success]After setup, restart NEXUS: [bold]python main.py[/bold][/success]")



# --- Command registry ---

COMMANDS = {
    "setup": {
        "anthropic": ("Setup Anthropic Claude API key", setup_anthropic),
        "github": ("Setup GitHub CLI authentication", setup_github),
    },
}


def run_cli(args: list[str]) -> bool:
    """Try to handle CLI args. Returns True if handled, False to continue to main()."""
    if not args:
        return False

    cmd = args[0]

    if cmd == "setup" and len(args) >= 2:
        sub = args[1]
        entry = COMMANDS.get("setup", {}).get(sub)
        if entry:
            _, func = entry
            func()
            return True
        console.print(f"[error]Unknown setup target: {sub}[/error]")
        console.print("Available: " + ", ".join(COMMANDS["setup"].keys()))
        return True

    if cmd == "setup":
        console.print("[bold]Available setup commands:[/bold]\n")
        for sub, (desc, _) in COMMANDS.get("setup", {}).items():
            console.print(f"  python main.py setup {sub}  — {desc}")
        return True

    return False
