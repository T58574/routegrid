"""NEXUS Interactive TUI — Textual-based split-screen terminal UI."""

from __future__ import annotations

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
            from cli.net_utils import format_web_urls
            urls = format_web_urls(state.web_host, state.web_port, state.auth_token)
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
        # Restore log handlers FIRST so shutdown-time logs don't hit the dead TUI
        root = logging.getLogger()
        root.handlers.clear()
        for h in self._original_handlers:
            root.addHandler(h)

        try:
            log_widget = self.query_one("#log", RichLog)
            log_widget.write(Text("  ⏻ NEXUS offline", style="dim"))
        except Exception:
            pass

        # Stop Uvicorn
        if self._uvicorn_server:
            self._uvicorn_server.should_exit = True

        # Stop scheduler
        if self.nexus_state and self.nexus_state.scheduler:
            try:
                sched = self.nexus_state.scheduler
                if sched.running:
                    sched.shutdown(wait=False)
            except Exception:
                pass

        # Close Telegram bot session
        if self.nexus_state and self.nexus_state.notifier:
            import asyncio
            try:
                asyncio.get_event_loop().create_task(self.nexus_state.notifier.close())
            except Exception:
                pass

        self.exit()
