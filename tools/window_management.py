import asyncio
import ctypes
import ctypes.wintypes
import logging

logger = logging.getLogger(__name__)

user32 = ctypes.windll.user32

# Window message constants
WM_CLOSE = 0x0010
SW_MINIMIZE = 6
SW_MAXIMIZE = 3
SW_RESTORE = 9
SWP_SHOWWINDOW = 0x0040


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


def _find_window(title: str) -> dict | None:
    """Find a window by title using fuzzy matching."""
    windows = _enum_windows()
    target = title.lower()

    # Exact match
    for w in windows:
        if w["title"].lower() == target:
            return w

    # Contains match
    for w in windows:
        if target in w["title"].lower():
            return w

    # Word match — any word from target appears in title
    target_words = target.split()
    for w in windows:
        wtitle = w["title"].lower()
        if any(word in wtitle for word in target_words):
            return w

    return None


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


async def focus_window(title: str) -> str:
    """Bring a window to the foreground by title (fuzzy match)."""

    def _work() -> str:
        w = _find_window(title)
        if not w:
            return f"Window '{title}' not found"
        hwnd = w["hwnd"]
        # Restore if minimized
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
        return f"Window focused: {w['title']}"

    return await asyncio.to_thread(_work)


async def minimize_window(title: str) -> str:
    """Minimize a window by title."""

    def _work() -> str:
        w = _find_window(title)
        if not w:
            return f"Window '{title}' not found"
        user32.ShowWindow(w["hwnd"], SW_MINIMIZE)
        return f"Window minimized: {w['title']}"

    return await asyncio.to_thread(_work)


async def maximize_window(title: str) -> str:
    """Maximize a window by title."""

    def _work() -> str:
        w = _find_window(title)
        if not w:
            return f"Window '{title}' not found"
        user32.ShowWindow(w["hwnd"], SW_MAXIMIZE)
        return f"Window maximized: {w['title']}"

    return await asyncio.to_thread(_work)


async def close_window(title: str) -> str:
    """Close a window by sending WM_CLOSE."""

    def _work() -> str:
        w = _find_window(title)
        if not w:
            return f"Window '{title}' not found"
        user32.PostMessageW(w["hwnd"], WM_CLOSE, 0, 0)
        return f"Window closed: {w['title']}"

    return await asyncio.to_thread(_work)


async def move_window(title: str, x: int, y: int, width: int, height: int) -> str:
    """Move and resize a window."""

    def _work() -> str:
        w = _find_window(title)
        if not w:
            return f"Window '{title}' not found"
        hwnd = w["hwnd"]
        # Restore if maximized/minimized
        if user32.IsIconic(hwnd) or user32.IsZoomed(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetWindowPos(hwnd, 0, x, y, width, height, SWP_SHOWWINDOW)
        return f"Window moved: {w['title']} -> ({x}, {y}, {width}x{height})"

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
        {
            "name": "focus_window",
            "description": (
                "Bring a window to the foreground by title. Uses fuzzy matching — "
                "you can use part of the window title (e.g. 'chrome', 'telegram', 'код')."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "Window title or part of it to search for",
                    },
                },
                "required": ["title"],
            },
            "func": focus_window,
        },
        {
            "name": "minimize_window",
            "description": "Minimize a window by title (fuzzy match).",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "Window title or part of it",
                    },
                },
                "required": ["title"],
            },
            "func": minimize_window,
        },
        {
            "name": "maximize_window",
            "description": "Maximize a window by title (fuzzy match).",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "Window title or part of it",
                    },
                },
                "required": ["title"],
            },
            "func": maximize_window,
        },
        {
            "name": "close_window",
            "description": (
                "Close a window by sending WM_CLOSE message. Uses fuzzy matching by title. "
                "This gracefully asks the window to close (app may show save dialog)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "Window title or part of it",
                    },
                },
                "required": ["title"],
            },
            "func": close_window,
        },
        {
            "name": "move_window",
            "description": (
                "Move and resize a window by title. Specify position (x, y) and size (width, height) in pixels."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {
                        "type": "string",
                        "description": "Window title or part of it",
                    },
                    "x": {
                        "type": "integer",
                        "description": "X position in pixels from left edge of screen",
                    },
                    "y": {
                        "type": "integer",
                        "description": "Y position in pixels from top edge of screen",
                    },
                    "width": {
                        "type": "integer",
                        "description": "Window width in pixels",
                    },
                    "height": {
                        "type": "integer",
                        "description": "Window height in pixels",
                    },
                },
                "required": ["title", "x", "y", "width", "height"],
            },
            "func": move_window,
        },
    ]
