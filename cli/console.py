"""Rich console configuration for NEXUS CLI output."""

import sys

from rich.console import Console
from rich.theme import Theme

# Windows: force UTF-8 for Unicode symbols (banner, icons, box-drawing)
if sys.platform == "win32":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

NEXUS_THEME = Theme({
    "info": "cyan",
    "success": "green",
    "warning": "yellow",
    "error": "bold red",
    "critical": "bold white on red",
    "accent": "magenta",
    "dim": "dim white",
    "header": "bold cyan",
    "component": "bold white",
    "url": "underline bright_cyan",
    "number": "bold bright_white",
    "provider": "bright_magenta",
    "tool": "bright_green",
})

console = Console(theme=NEXUS_THEME)
