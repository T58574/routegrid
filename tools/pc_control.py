"""PC control tools — volume, brightness, system actions."""

import asyncio
import subprocess
import logging
import tempfile
import time
import os
import webbrowser

logger = logging.getLogger(__name__)


async def type_text(text: str) -> str:
    """Type text using pyautogui."""
    import pyautogui
    # Brief delay to let focus settle away from the NEXUS web UI chat input.
    # Without this, pyautogui types into #chat-input if triggered from the browser.
    await asyncio.sleep(0.5)
    await asyncio.to_thread(pyautogui.write, text, interval=0.02)
    return f"Typed {len(text)} characters"


async def press_key(key: str) -> str:
    """Press a keyboard key or hotkey (e.g. 'enter', 'ctrl+c')."""
    import pyautogui
    # Brief delay to let focus settle away from the NEXUS web UI (same reason as type_text).
    await asyncio.sleep(0.3)
    if "+" in key:
        keys = key.split("+")
        await asyncio.to_thread(pyautogui.hotkey, *keys)
    else:
        await asyncio.to_thread(pyautogui.press, key)
    return f"Pressed {key}"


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
        await asyncio.to_thread(
            subprocess.run,
            ["powershell", "-command", "Set-Clipboard -Value ([Console]::In.ReadToEnd())"],
            input=text,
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
