"""TUI log handler — routes Python logging into Textual RichLog widget."""

import logging
from datetime import datetime

from rich.text import Text


class TUILogHandler(logging.Handler):
    """Sends log records to a Textual RichLog widget (thread-safe)."""

    LEVEL_STYLES = {
        logging.DEBUG: "dim",
        logging.INFO: "cyan",
        logging.WARNING: "yellow",
        logging.ERROR: "bold red",
        logging.CRITICAL: "bold white on red",
    }

    def __init__(self, app, widget_id: str = "log"):
        super().__init__()
        self._app = app
        self._widget_id = widget_id

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if not self._app.is_running:
                return

            style = self.LEVEL_STYLES.get(record.levelno, "")
            ts = datetime.fromtimestamp(record.created).strftime("%H:%M:%S")
            name = record.name
            msg = self.format(record) if self.formatter else record.getMessage()
            # Strip the name prefix if formatter already includes it
            if msg.startswith(f"{name} — "):
                msg = msg[len(f"{name} — "):]

            line = Text()
            line.append(f"[{ts}] ", style="dim")
            line.append(f"{name}", style="bold dim")
            line.append(" — ", style="dim")
            line.append(msg, style=style)

            self._app.call_from_thread(self._write, line)
        except (RuntimeError, Exception):
            # App shutting down — silently drop the record
            pass

    def _write(self, text: Text) -> None:
        try:
            widget = self._app.query_one(f"#{self._widget_id}")
            widget.write(text)
        except Exception:
            pass
