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
        if today != self._current_date:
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
        except Exception:
            pass

    def close(self):
        if self._current_file:
            try:
                self._current_file.close()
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

    # Daily file handlers
    root.addHandler(_DailyJsonHandler(LOGS_DIR, error_only=False))
    root.addHandler(_DailyJsonHandler(LOGS_DIR, error_only=True))

    root.setLevel(level)

    for name in (
        "httpx",
        "httpcore",
        "apscheduler",
        "apscheduler.scheduler",
        "apscheduler.executors",
        "uvicorn",
        "uvicorn.access",
        "uvicorn.error",
        "asyncio",
        "aiosqlite",
    ):
        logging.getLogger(name).setLevel(logging.WARNING)
