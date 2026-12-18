"""NEXUS CLI startup banner renderer."""

import sys
from datetime import datetime
from rich.panel import Panel
from cli.console import console

ASCII_ART = """\
[cyan] ███╗   ██╗███████╗██╗  ██╗██╗   ██╗███████╗[/cyan]
[cyan] ████╗  ██║██╔════╝╚██╗██╔╝██║   ██║██╔════╝[/cyan]
[cyan] ██╔██╗ ██║█████╗   ╚███╔╝ ██║   ██║███████╗[/cyan]
[cyan] ██║╚██╗██║██╔══╝   ██╔██╗ ██║   ██║╚════██║[/cyan]
[cyan] ██║ ╚████║███████╗██╔╝ ██╗╚██████╔╝███████║[/cyan]
[cyan] ╚═╝  ╚═══╝╚══════╝╚═╝  ╚═╝ ╚═════╝ ╚══════╝[/cyan]

[accent]       ◈  Personal AI Assistant  ◈[/accent]"""


def print_banner(version: str = "1.0") -> None:
    py = sys.version_info
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    console.print(Panel(ASCII_ART, border_style="cyan", padding=(0, 2)))
    console.print(
        f"[dim]  Python {py.major}.{py.minor}.{py.micro}  ·  v{version}  ·  {now}[/dim]\n"
    )
