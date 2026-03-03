"""NEXUS Interactive TUI — Textual-based split-screen terminal UI."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

import psutil
from rich.text import Text

from textual.app import App, ComposeResult
from textual.widgets import Static, RichLog, Input
from textual import work

CSS_PATH = Path(__file__).parent / "nexus.tcss"


@dataclass
class NexusState:
    """Holds refs to all NEXUS components for TUI commands."""
    router: object = None
    orchestrator: object = None
    scheduler: object = None
    memory: object = None
    symbiont_engine: object = None
    content_manager: object = None
    summarizer: object = None
    web_app: object = None
    web_host: str = "127.0.0.1"
    web_port: int = 8765
    auth_token: str = ""
    web_public_host: str = ""
    storage_name: str = ""
    tools_count: int = 0
    skills_count: int = 0
    feeds_count: int = 0
    provider_names: list[str] = field(default_factory=list)
    mcp_manager: object = None
    notifier: object = None


class StatusHeader(Static):
    """Top bar: title + CPU/RAM + clock. Refreshes every 5s."""

    def on_mount(self) -> None:
        self.set_interval(5, self._refresh)
        self._refresh()

    def _refresh(self) -> None:
        cpu = psutil.cpu_percent(interval=0)
        mem = psutil.virtual_memory().percent
        now = datetime.now().strftime("%H:%M")
        self.update(f" NEXUS │ CPU {cpu:.0f}% │ RAM {mem:.0f}% │ {now} ")


class NexusApp(App):
    """Main Textual application for NEXUS."""

    TITLE = "NEXUS"
    CSS_PATH = CSS_PATH
    BINDINGS = [
        ("ctrl+q", "quit", "Quit"),
    ]

    nexus_state: Optional[NexusState] = None
    _uvicorn_server = None
    _original_handlers: list = []
    _shutdown_started: bool = False

    def compose(self) -> ComposeResult:
        yield StatusHeader(id="status-header")
        yield RichLog(id="log", highlight=True, markup=True, wrap=True)
        yield Input(placeholder="nexus> type 'help' for commands", id="input-box")
        yield Static(
            " help · status · providers · url · copy · reload · clear · quit  │  Ctrl+Q exit ",
            id="footer-bar",
        )

    def on_mount(self) -> None:
        # Save and replace root logger handlers with TUI handler
        from cli.tui_logging import TUILogHandler

        root = logging.getLogger()
        self._original_handlers = list(root.handlers)
        root.handlers.clear()

        tui_handler = TUILogHandler(self, widget_id="log")
        tui_handler.setFormatter(logging.Formatter("%(name)s — %(message)s"))
        root.addHandler(tui_handler)
        root.setLevel(logging.INFO)

        # Suppress noisy loggers
        for name in (
            "httpx", "httpcore",
            "apscheduler", "apscheduler.scheduler", "apscheduler.executors",
            "uvicorn", "uvicorn.access", "uvicorn.error",
            "asyncio", "aiosqlite",
        ):
            logging.getLogger(name).setLevel(logging.WARNING)

        # Write banner to log widget
        self._write_banner()

        # Start initialization in background worker
        self._run_initialization()

    def _write_banner(self) -> None:
        log_widget = self.query_one("#log", RichLog)
        banner = Text()
        banner.append("███╗   ██╗███████╗██╗  ██╗██╗   ██╗███████╗\n", style="cyan")
        banner.append("████╗  ██║██╔════╝╚██╗██╔╝██║   ██║██╔════╝\n", style="cyan")
        banner.append("██╔██╗ ██║█████╗   ╚███╔╝ ██║   ██║███████╗\n", style="cyan")
        banner.append("██║╚██╗██║██╔══╝   ██╔██╗ ██║   ██║╚════██║\n", style="cyan")
        banner.append("██║ ╚████║███████╗██╔╝ ██╗╚██████╔╝███████║\n", style="cyan")
        banner.append("╚═╝  ╚═══╝╚══════╝╚═╝  ╚═╝ ╚═════╝ ╚══════╝\n", style="cyan")
        banner.append("       ◈  Personal AI Assistant  ◈", style="magenta")
        log_widget.write(banner)
        log_widget.write(Text())  # blank line

    @work(group="init", exclusive=True)
    async def _run_initialization(self) -> None:
        """Initialize all NEXUS components, then start Uvicorn."""
        log_widget = self.query_one("#log", RichLog)

        def write_cb(renderable):
            # Async workers run in the same event loop, safe to write directly
            log_widget.write(renderable)

        try:
            from main import initialize_nexus
            state = await initialize_nexus(write_callback=write_cb)
            self.nexus_state = state

            # Show URLs
            from cli.net_utils import format_web_urls_with_public_host
            urls = format_web_urls_with_public_host(
                state.web_host,
                state.web_port,
                state.auth_token,
                state.web_public_host,
            )
            url_text = Text()
            for url in urls:
                url_text.append("  🌐 ", style="bold")
                url_text.append(url, style="underline bright_cyan")
                url_text.append("\n")
            log_widget.write(Text())
            log_widget.write(url_text)

            # Start Uvicorn
            self._start_uvicorn(state)

        except Exception as e:
            error_text = Text(f"\n  ✗ Initialization failed: {e}", style="bold red")
            log_widget.write(error_text)
            logging.getLogger("NEXUS").exception("Initialization failed")

    @work(group="uvicorn", exclusive=True)
    async def _start_uvicorn(self, state: NexusState) -> None:
        """Run Uvicorn as a Textual background worker."""
        import uvicorn

        config = uvicorn.Config(
            state.web_app,
            host=state.web_host,
            port=state.web_port,
            log_level="warning",
        )
        server = uvicorn.Server(config)
        self._uvicorn_server = server
        await server.serve()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        raw = event.value
        event.input.value = ""

        if not raw.strip():
            return

        log_widget = self.query_one("#log", RichLog)

        # Echo the command
        prompt_line = Text()
        prompt_line.append("nexus> ", style="bold cyan")
        prompt_line.append(raw)
        log_widget.write(prompt_line)

        # Dispatch
        from cli.tui_commands import dispatch
        result = dispatch(self, raw)
        if result is not None:
            log_widget.write(result)

    def action_quit(self) -> None:
        """Graceful shutdown."""
        if self._shutdown_started:
            return
        self._shutdown_started = True
        self._run_shutdown()

    @work(group="shutdown", exclusive=True)
    async def _run_shutdown(self) -> None:
        # Restore log handlers first so cleanup logs are always visible.
        root = logging.getLogger()
        root.handlers.clear()
        for h in self._original_handlers:
            root.addHandler(h)

        try:
            log_widget = self.query_one("#log", RichLog)
            log_widget.write(Text("  ⏻ NEXUS offline", style="dim"))
        except Exception:
            pass

        # Stop Uvicorn.
        if self._uvicorn_server:
            self._uvicorn_server.should_exit = True

        state = self.nexus_state

        # Stop MCP first while event loop is alive and task context is stable.
        if state and state.mcp_manager:
            try:
                await state.mcp_manager.stop()
            except Exception:
                logging.getLogger("NEXUS").exception("MCP shutdown failed")

        # Stop scheduler jobs.
        if state and state.scheduler:
            try:
                sched = state.scheduler
                if sched.running:
                    sched.shutdown(wait=False)
            except Exception:
                pass

        # Close notifier session.
        if state and state.notifier:
            try:
                await state.notifier.close()
            except Exception:
                pass

        # Close shared DB pool.
        try:
            from memory.db import close_pool
            await close_pool()
        except Exception:
            pass

        # Let pending callbacks flush before exiting the app loop.
        await asyncio.sleep(0)
        self.exit()
