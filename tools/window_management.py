"""Window management tool — focus, minimize, restore windows."""

import asyncio
import ctypes
import ctypes.wintypes
import logging

logger = logging.getLogger(__name__)

user32 = ctypes.windll.user32


def _enum_windows() -> list[dict]:
    """Enumerate all visible windows with titles."""
    windows = []

    def callback(hwnd, _):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length == 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if title:
            windows.append({"hwnd": hwnd, "title": title})
        return True

    WNDENUMPROC = ctypes.WINFUNCTYPE(
        ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM
    )
    user32.EnumWindows(WNDENUMPROC(callback), 0)
    return windows


async def list_windows() -> str:
    """List all visible windows with titles."""

    def _work() -> str:
        windows = _enum_windows()
        if not windows:
            return "No visible windows found"
        lines = [f"Open windows ({len(windows)}):"]
        for w in windows:
            lines.append(f"  - {w['title']}")
        return "\n".join(lines)

    return await asyncio.to_thread(_work)


def get_tool_definitions() -> list[dict]:
    """Return tool definitions for registration."""
    return [
        {
            "name": "list_windows",
            "description": "List all visible windows with their titles.",
            "parameters": {"type": "object", "properties": {}},
            "func": list_windows,
        },
    ]
