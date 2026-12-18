"""Async utils — bg task mgmt."""

import asyncio, logging
from typing import Coroutine

log = logging.getLogger(__name__)

_bg: set[asyncio.Task] = set()
_bg_tasks = _bg


def safe_bg(c: Coroutine, n: str = "") -> asyncio.Task:
    t = asyncio.ensure_future(_wrap(c, n))
    _bg.add(t)
    t.add_done_callback(_bg.discard)
    return t


async def _wrap(c: Coroutine, n: str) -> None:
    try:
        await c
    except asyncio.CancelledError:
        pass
    except Exception:
        l = n or "unnamed"
        log.exception("Bg task '%s' failed", l)


async def cancel_all_bg() -> None:
    if not _bg:
        return
    log.info("Cancelling %d bg tasks...", len(_bg))
    for t in list(_bg):
        t.cancel()
    await asyncio.gather(*_bg, return_exceptions=True)
    _bg.clear()


async def cancel_all_bg_tasks() -> None:
    await cancel_all_bg()
