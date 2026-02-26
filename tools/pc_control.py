import asyncio
import subprocess
import logging
import tempfile
import time
import os
import webbrowser

import psutil

from tools.app_database import AppDatabase

logger = logging.getLogger(__name__)


def _find_running_process(process_name: str) -> list[psutil.Process]:
    """Find running processes matching the given name (case-insensitive)."""
    result = []
    target = process_name.lower()
    # Ensure we match with .exe suffix
    if not target.endswith(".exe"):
        target_exe = target + ".exe"
    else:
        target_exe = target
        target = target.removesuffix(".exe")

    for proc in psutil.process_iter(["name", "pid"]):
        try:
            pname = proc.info["name"].lower()
            if pname == target_exe or pname == target:
                result.append(proc)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return result


async def open_application(name: str) -> str:
    """Open a Windows application by name using the app database."""
    db = AppDatabase()

    # Try exact match first
    app = db.find_app(name)

    if not app:
        # Fuzzy search for suggestions
        suggestions = db.search_apps(name, limit=5)
        if suggestions:
            # If top result has a high enough score, use it
            from tools.app_database import _match_score
            top = suggestions[0]
            if _match_score(name, top) >= 0.7:
                app = top
            else:
                names = ", ".join(s.name for s in suggestions)
                return f"App '{name}' not found. Similar: {names}"
        else:
            return f"App '{name}' not found in database"

    # Check if already running
    proc_name = app.process_name or app.executable
    running = await asyncio.to_thread(_find_running_process, proc_name)
    if running:
        pids = ", ".join(str(p.pid) for p in running)
        return f"App '{app.name}' already running (PID: {pids})"

    # Determine launch command
    if app.installed and app.installed_path:
        cmd = f'"{app.installed_path}"'
    elif app.launch_cmd:
        cmd = app.launch_cmd
    else:
        return f"App '{app.name}' found but not installed"

    try:
        await asyncio.to_thread(
            subprocess.Popen, cmd, shell=True
        )
        return f"Launched: {app.name}"
    except Exception as e:
        return f"Failed to launch '{app.name}': {e}"


async def close_application(name: str) -> str:
    """Close a running application by name using the app database."""
    db = AppDatabase()

    # Look up in database to get correct process name
    app = db.find_app(name)

    if app:
        proc_name = app.process_name or app.executable
    else:
        # Fallback: try as raw process name
        proc_name = name if name.endswith(".exe") else name + ".exe"

    # Check if the process is actually running
    running = await asyncio.to_thread(_find_running_process, proc_name)
    if not running:
        display_name = app.name if app else name
        return f"Process '{display_name}' not running"

    # Kill the process
    exe_name = proc_name if proc_name.endswith(".exe") else proc_name + ".exe"
    try:
        result = await asyncio.to_thread(
            subprocess.run,
            ["taskkill", "/IM", exe_name, "/F"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        display_name = app.name if app else name
        if result.returncode == 0:
            pids = ", ".join(str(p.pid) for p in running)
            return f"Closed: {display_name} (PID: {pids})"
        return f"Failed to close '{display_name}': {result.stderr.strip()}"
    except Exception as e:
        display_name = app.name if app else name
        return f"Failed to close '{display_name}': {e}"


async def list_applications(category: str = "") -> str:
    """List available/installed applications, optionally filtered by category."""
    db = AppDatabase()

    if category:
        apps = db.get_by_category(category)
        if not apps:
            return f"Category '{category}' not found or empty"
    else:
        apps = db.get_installed_apps()

    if not apps:
        return "No installed apps found"

    lines = []
    for app in sorted(apps, key=lambda a: a.name):
        status = "✓" if app.installed else "✗"
        lines.append(f"  {status} {app.name} ({app.category})")

    header = f"Apps in category '{category}'" if category else "Installed apps"
    return f"{header} ({len(lines)}):\n" + "\n".join(lines)


async def search_application(query: str) -> str:
    """Search the app database and return matches."""
    db = AppDatabase()

    results = db.search_apps(query, limit=10)
    if not results:
        return f"No results for '{query}'"

    lines = []
    for app in results:
        status = "installed" if app.installed else "not installed"
        aliases = ", ".join(app.aliases[:3]) if app.aliases else ""
        alias_str = f" (aliases: {aliases})" if aliases else ""
        lines.append(f"  - {app.name}{alias_str} [{app.category}] — {status}")

    return f"Search results '{query}' ({len(results)}):\n" + "\n".join(lines)


async def type_text(text: str) -> str:
    """Type text using pyautogui."""
    import pyautogui
    await asyncio.to_thread(pyautogui.write, text, interval=0.02)
    return f"Typed {len(text)} characters"


async def press_key(key: str) -> str:
    """Press a keyboard key or hotkey (e.g. 'enter', 'ctrl+c')."""
    import pyautogui
    if "+" in key:
        keys = key.split("+")
        await asyncio.to_thread(pyautogui.hotkey, *keys)
    else:
        await asyncio.to_thread(pyautogui.press, key)
    return f"Pressed {key}"


async def media_control(action: str) -> str:
    """Control media playback: play, pause, next, previous."""
    import pyautogui
    key_map = {
        "play": "playpause",
        "pause": "playpause",
        "next": "nexttrack",
        "previous": "prevtrack",
    }
    key = key_map.get(action.lower())
    if not key:
        return f"Unknown media action: {action}"
    await asyncio.to_thread(pyautogui.press, key)
    return f"Media: {action}"


async def take_screenshot() -> str:
    """Take a screenshot and save to temp file."""
    import pyautogui

    def _capture() -> str:
        screenshot = pyautogui.screenshot()
        path = os.path.join(tempfile.gettempdir(), f"nexus_screenshot_{int(time.time())}.png")
        screenshot.save(path)
        return path

    path = await asyncio.to_thread(_capture)
    return f"Screenshot saved: {path}"


async def open_url(url: str) -> str:
    """Open a URL in the default browser."""
    try:
        await asyncio.to_thread(webbrowser.open, url)
        return f"Opened URL: {url}"
    except Exception as e:
        return f"Failed to open URL: {e}"


async def get_clipboard() -> str:
    """Get current clipboard text content."""
    try:
        result = await asyncio.to_thread(
            subprocess.run,
            ["powershell", "-command", "Get-Clipboard"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        text = result.stdout.strip()
        return text if text else "(clipboard is empty)"
    except Exception as e:
        return f"Failed to read clipboard: {e}"


async def set_clipboard(text: str) -> str:
    """Set clipboard text content."""
    try:
        escaped = text.replace("'", "''")
        result = await asyncio.to_thread(
            subprocess.run,
            ["powershell", "-command", f"Set-Clipboard -Value '{escaped}'"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return f"Clipboard set ({len(text)} chars)"
    except Exception as e:
        return f"Failed to set clipboard: {e}"


async def system_command(action: str) -> str:
    """Execute a safe system command (lock, sleep)."""
    commands = {
        "lock": "rundll32.exe user32.dll,LockWorkStation",
        "sleep": "rundll32.exe powrprof.dll,SetSuspendState 0,1,0",
    }
    cmd = commands.get(action.lower())
    if not cmd:
        return f"Unknown or disallowed action: {action}. Allowed: lock, sleep"
    try:
        await asyncio.to_thread(subprocess.run, cmd, shell=True, timeout=5)
        return f"Executed: {action}"
    except Exception as e:
        return f"Failed to execute {action}: {e}"


def get_tool_definitions() -> list[dict]:
    """Return tool definitions for registration."""
    return [
        {
            "name": "open_application",
            "description": (
                "Open a Windows application by name. Supports Russian and English names, "
                "aliases, and fuzzy matching."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Application name to open (English or Russian, e.g. 'chrome', 'блокнот', 'telegram')",
                    },
                },
                "required": ["name"],
            },
            "func": open_application,
        },
        {
            "name": "close_application",
            "description": (
                "Close a running Windows application by name. Looks up the correct process name "
                "from the app database and verifies the process is running before attempting to close it."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Application name to close (e.g. 'chrome', 'notepad', 'telegram')",
                    },
                },
                "required": ["name"],
            },
            "func": close_application,
        },
        {
            "name": "list_applications",
            "description": (
                "List available applications on this PC. Without a category, lists all installed apps. "
                "With a category filter, lists all known apps in that category (installed or not)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "category": {
                        "type": "string",
                        "enum": [
                            "",
                            "system",
                            "browser",
                            "communication",
                            "development",
                            "media",
                            "office",
                            "graphics",
                            "games",
                            "utilities",
                        ],
                        "description": "App category to filter by. Empty string for all installed apps.",
                    },
                },
                "required": [],
            },
            "func": list_applications,
        },
        {
            "name": "search_application",
            "description": (
                "Search the app database by name, alias, or keyword using fuzzy matching. "
                "Returns up to 10 matching apps with their install status and category. "
                "Use this to find apps before opening them, or to check if an app is available."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search query — app name, alias, or keyword (e.g. 'photo editor', 'браузер', 'code')",
                    },
                },
                "required": ["query"],
            },
            "func": search_application,
        },
        {
            "name": "type_text",
            "description": "Type text on the keyboard at the current cursor position.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Text to type"},
                },
                "required": ["text"],
            },
            "func": type_text,
        },
        {
            "name": "press_key",
            "description": "Press a keyboard key or hotkey combo (e.g. 'enter', 'ctrl+c', 'alt+tab').",
            "parameters": {
                "type": "object",
                "properties": {
                    "key": {"type": "string", "description": "Key or hotkey combo to press"},
                },
                "required": ["key"],
            },
            "func": press_key,
        },
        {
            "name": "media_control",
            "description": "Control media playback: play, pause, next, previous.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["play", "pause", "next", "previous"],
                        "description": "Media action to perform",
                    },
                },
                "required": ["action"],
            },
            "func": media_control,
        },
        {
            "name": "take_screenshot",
            "description": "Take a screenshot of the screen and save it to a temp file.",
            "parameters": {"type": "object", "properties": {}},
            "func": take_screenshot,
        },
        {
            "name": "open_url",
            "description": "Open a URL in the default web browser.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "URL to open"},
                },
                "required": ["url"],
            },
            "func": open_url,
        },
        {
            "name": "get_clipboard",
            "description": "Get the current text content from the system clipboard.",
            "parameters": {"type": "object", "properties": {}},
            "func": get_clipboard,
        },
        {
            "name": "set_clipboard",
            "description": "Set the system clipboard to the given text.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "Text to copy to clipboard"},
                },
                "required": ["text"],
            },
            "func": set_clipboard,
        },
        {
            "name": "system_command",
            "description": "Execute a safe system command. Allowed actions: lock (lock workstation), sleep (put PC to sleep).",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["lock", "sleep"],
                        "description": "System action to perform",
                    },
                },
                "required": ["action"],
            },
            "func": system_command,
        },
    ]
