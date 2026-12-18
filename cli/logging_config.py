import json
import logging
import os
import traceback
from datetime import datetime

from rich.logging import RichHandler
from cli.console import console

LOGS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "logs")


class _DailyJsonHandler(logging.Handler):
    """Writes JSON-structured log entries to logs/YYYY-MM-DD[suffix].log, rotating at midnight."""

    def __init__(self, logs_dir: str, error_only: bool = False):
        super().__init__()
        self._logs_dir = logs_dir
        self._error_only = error_only
        self._current_date: str | None = None
        self._current_file = None
        os.makedirs(logs_dir, exist_ok=True)

    def _get_file(self):
        today = datetime.now().strftime("%Y-%m-%d")
        if self._current_file and self._current_file.closed:
            self._current_file = None
            self._current_date = None

        if today != self._current_date or self._current_file is None:
            if self._current_file:
                try:
                    self._current_file.close()
                except Exception:
                    pass
            suffix = "-errors" if self._error_only else ""
            path = os.path.join(self._logs_dir, f"{today}{suffix}.log")
            self._current_file = open(path, "a", encoding="utf-8")  # noqa: WPS515
            self._current_date = today
        return self._current_file

    def emit(self, record: logging.LogRecord):
        if self._error_only and record.levelno < logging.ERROR:
            return
        # Skip DEBUG — only INFO, WARNING, ERROR, CRITICAL go to files
        if record.levelno < logging.INFO:
            return
        if getattr(self, "_closed", False):
            return
        try:
            entry: dict = {
                "ts": datetime.fromtimestamp(record.created).isoformat(
                    timespec="milliseconds"
                ),
                "level": record.levelname,
                "name": record.name,
                "msg": record.getMessage(),
            }
            if record.exc_info:
                entry["exc"] = "".join(
                    traceback.format_exception(*record.exc_info)
                ).strip()
            f = self._get_file()
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            f.flush()
        except Exception as e:
            import sys

            print(f"[LOGGING ERROR] Failed to write log entry: {e}", file=sys.stderr)

    def close(self):
        current_file = self._current_file
        self._current_file = None
        self._current_date = None
        if current_file:
            try:
                current_file.close()
            except Exception:
                pass
        super().close()


def setup_logging(level: int = logging.INFO) -> None:
    handler = RichHandler(
        console=console,
        show_path=False,
        show_time=True,
        rich_tracebacks=True,
        tracebacks_show_locals=True,
        markup=True,
        log_time_format="[%H:%M:%S]",
    )
    handler.setFormatter(logging.Formatter("%(name)s — %(message)s"))

    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)

    # Verify logs directory is writable before adding file handlers
    try:
        os.makedirs(LOGS_DIR, exist_ok=True)
        # Test write permission
        test_file = os.path.join(LOGS_DIR, ".write_test")
        with open(test_file, "w") as f:
            f.write("")
        os.remove(test_file)
    except Exception as e:
        import sys

        print(
            f"[LOGGING SETUP] Warning: logs directory {LOGS_DIR} not writable: {e}",
            file=sys.stderr,
        )

    # Daily file handlers
    root.addHandler(_DailyJsonHandler(LOGS_DIR, error_only=False))
    root.addHandler(_DailyJsonHandler(LOGS_DIR, error_only=True))

    root.setLevel(level)

    for name in (
        "httpx",
        "httpcore",
        "uvicorn",
        "uvicorn.access",
        "uvicorn.error",
        "asyncio",
        "aiosqlite",
    ):
        logging.getLogger(name).setLevel(logging.WARNING)

    # Log startup configuration (after all handlers and level are set)
    root.info(
        f"Logging setup complete: level={logging.getLevelName(level)}, logs_dir={LOGS_DIR}, handlers={len(root.handlers)}"
    )
