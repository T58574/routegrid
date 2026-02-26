import logging
from rich.logging import RichHandler
from cli.console import console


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
    root.setLevel(level)

    for name in (
        "httpx", "httpcore",
        "apscheduler", "apscheduler.scheduler", "apscheduler.executors",
        "uvicorn", "uvicorn.access", "uvicorn.error",
        "asyncio", "aiosqlite",
    ):
        logging.getLogger(name).setLevel(logging.WARNING)
