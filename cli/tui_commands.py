"""TUI command registry — dispatches user input from the Input widget."""

from __future__ import annotations

import logging
import subprocess
import sys
from typing import TYPE_CHECKING

import psutil
from rich.table import Table
from rich.text import Text

from cli.net_utils import format_web_urls_with_public_host

if TYPE_CHECKING:
    from cli.tui import NexusApp

logger = logging.getLogger(__name__)


def _copy_to_clipboard(app: NexusApp, text: str) -> bool:
    """Copy text to clipboard. OSC 52 via Textual + clip.exe fallback on Windows."""
    try:
        app.copy_to_clipboard(text)
    except Exception:
        pass
    # Windows fallback — clip.exe is always available and reliable
    if sys.platform == "win32":
        try:
            subprocess.run(
                ["clip"], input=text.encode("utf-16-le"),
                check=True, creationflags=subprocess.CREATE_NO_WINDOW,
            )
            return True
        except Exception:
            pass
    return True


def _cmd_help(app: NexusApp, args: str) -> Text | Table:
    tbl = Table(title="Commands", border_style="cyan", show_header=False, box=None, padding=(0, 2))
    tbl.add_column(style="bold cyan")
    tbl.add_column(style="dim")
    tbl.add_row("help", "Show this table")
    tbl.add_row("status", "System status (CPU/RAM/providers/tools)")
    tbl.add_row("providers", "Provider list with health info")
    tbl.add_row("reload", "Hot-reload models.yaml")
    tbl.add_row("url", "Show Web UI URLs (auto-copies to clipboard)")
    tbl.add_row("copy [url|log]", "Copy URL or last 20 log lines to clipboard")
    tbl.add_row("logs [level]", "Change log level (debug/info/warning/error)")
    tbl.add_row("clear", "Clear log area")
    tbl.add_row("quit / exit", "Graceful shutdown")
    return tbl


def _cmd_status(app: NexusApp, args: str) -> Table:
    tbl = Table(title="NEXUS Status", border_style="cyan", show_header=False, box=None, padding=(0, 1))
    tbl.add_column(justify="right", style="dim")
    tbl.add_column()

    cpu = psutil.cpu_percent(interval=0.1)
    mem = psutil.virtual_memory()
    disk = psutil.disk_usage("/")

    tbl.add_row("CPU", Text(f"{cpu:.0f}%", style="bold"))
    tbl.add_row("RAM", Text(f"{mem.percent:.0f}% ({mem.used // (1024**3):.1f}/{mem.total // (1024**3):.1f} GB)", style="bold"))
    tbl.add_row("Disk", Text(f"{disk.percent:.0f}%", style="bold"))

    state = app.nexus_state
    if state:
        providers = list(state.router.providers.keys()) if state.router else []
        tbl.add_row("Providers", Text(", ".join(providers) if providers else "none", style="bright_magenta"))
        tbl.add_row("Tools", Text(str(state.tools_count), style="bold"))
        tbl.add_row("Skills", Text(str(state.skills_count), style="bold"))
        tbl.add_row("Feeds", Text(str(state.feeds_count), style="bold"))
        tbl.add_row("Storage", Text(state.storage_name, style="dim"))

    return tbl


def _cmd_providers(app: NexusApp, args: str) -> Table | Text:
    state = app.nexus_state
    if not state or not state.router:
        return Text("Not initialized yet", style="warning")

    tbl = Table(title="Providers", border_style="cyan", padding=(0, 1))
    tbl.add_column("Name", style="bright_magenta")
    tbl.add_column("Available", justify="center")
    tbl.add_column("Models", style="dim")

    for name, prov in state.router.providers.items():
        available = prov.is_available()
        status = Text("✓", style="green") if available else Text("✗", style="red")
        models = ", ".join(prov.models) if hasattr(prov, "models") else "—"
        tbl.add_row(name, status, models)

    return tbl


def _cmd_reload(app: NexusApp, args: str) -> Text:
    state = app.nexus_state
    if not state or not state.router:
        return Text("Not initialized yet", style="warning")

    try:
        from providers.loader import reload_config, create_providers, get_routing_table
        from providers.base import TaskType

        config = reload_config()
        new_routing, new_routing_light = get_routing_table(config)
        new_providers = create_providers(config)

        state.router.providers.clear()
        state.router.update_config(new_routing, new_routing_light)
        registered = []
        for prov in new_providers:
            try:
                if prov.is_available():
                    state.router.register(prov)
                    registered.append(prov.name)
            except Exception as e:
                logger.warning(f"Failed to register {prov.name}: {e}")

        summary_route = state.router.select_provider(TaskType.CHAT)
        if summary_route and state.summarizer:
            _, smodel = summary_route
            gateway = state.orchestrator.llm_gateway if state.orchestrator else None
            state.summarizer.configure(gateway, smodel)

        logger.info(f"Models reloaded. Providers: {registered}")
        return Text(f"✓ Reloaded. Providers: {', '.join(registered)}", style="green")
    except Exception as e:
        logger.error(f"Reload failed: {e}")
        return Text(f"✗ Reload failed: {e}", style="red")


def _cmd_url(app: NexusApp, args: str) -> Text:
    state = app.nexus_state
    if not state:
        return Text("Not initialized yet", style="warning")

    urls = format_web_urls_with_public_host(
        state.web_host,
        state.web_port,
        state.auth_token,
        state.web_public_host,
    )
    # Auto-copy first URL to clipboard
    if urls:
        _copy_to_clipboard(app, urls[0])

    result = Text()
    for url in urls:
        result.append("  🌐 ", style="bold")
        result.append(url, style="underline bright_cyan")
        result.append("\n")
    result.append("  ✓ Copied to clipboard", style="green")
    return result


def _cmd_copy(app: NexusApp, args: str) -> Text:
    target = args.strip().lower()

    if target in ("url", ""):
        state = app.nexus_state
        if not state:
            return Text("Not initialized yet", style="warning")
        urls = format_web_urls_with_public_host(
            state.web_host,
            state.web_port,
            state.auth_token,
            state.web_public_host,
        )
        if urls:
            _copy_to_clipboard(app, urls[0])
            return Text(f"✓ Copied: {urls[0]}", style="green")
        return Text("No URLs available", style="yellow")

    if target == "log":
        try:
            widget = app.query_one("#log")
            # RichLog stores lines internally
            lines = []
            for line in widget._lines[-20:]:
                lines.append(line.plain if hasattr(line, "plain") else str(line))
            text = "\n".join(lines)
            _copy_to_clipboard(app, text)
            return Text(f"✓ Copied last {len(lines)} log lines", style="green")
        except Exception as e:
            return Text(f"✗ Failed: {e}", style="red")

    return Text("Usage: copy [url|log]", style="dim")


def _cmd_logs(app: NexusApp, args: str) -> Text:
    levels = {"debug": logging.DEBUG, "info": logging.INFO, "warning": logging.WARNING, "error": logging.ERROR}
    level_name = args.strip().lower() if args.strip() else ""
    if level_name not in levels:
        current = logging.getLevelName(logging.getLogger().level)
        return Text(f"Current: {current}. Usage: logs [debug|info|warning|error]", style="dim")

    logging.getLogger().setLevel(levels[level_name])
    return Text(f"✓ Log level set to {level_name.upper()}", style="green")


def _cmd_clear(app: NexusApp, args: str):
    try:
        widget = app.query_one("#log")
        widget.clear()
    except Exception:
        pass
    return None


COMMANDS = {
    "help": _cmd_help,
    "status": _cmd_status,
    "providers": _cmd_providers,
    "reload": _cmd_reload,
    "url": _cmd_url,
    "copy": _cmd_copy,
    "logs": _cmd_logs,
    "clear": _cmd_clear,
    "quit": None,
    "exit": None,
}


def dispatch(app: NexusApp, raw_input: str):
    """Parse and dispatch a command. Returns renderable or None."""
    raw = raw_input.strip()
    if not raw:
        return None

    parts = raw.split(None, 1)
    cmd = parts[0].lower()
    args = parts[1] if len(parts) > 1 else ""

    if cmd in ("quit", "exit"):
        app.action_quit()
        return None

    handler = COMMANDS.get(cmd)
    if handler is None:
        return Text(f"Unknown command: {cmd}. Type 'help' for list.", style="yellow")

    return handler(app, args)
