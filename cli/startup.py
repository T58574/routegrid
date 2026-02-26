from typing import Callable, Optional

from rich.table import Table
from rich.text import Text
from cli.console import console


class StartupDisplay:
    def __init__(self, write_callback: Optional[Callable] = None):
        self._write = write_callback

    def _output(self, renderable) -> None:
        if self._write:
            self._write(renderable)
        else:
            console.print(renderable)

    def step(self, name: str, status: str = "ok", detail: str = "") -> None:
        icons = {
            "ok": ("✓", "success"),
            "warn": ("⚠", "warning"),
            "fail": ("✗", "error"),
            "skip": ("○", "dim"),
        }
        icon, style = icons.get(status, ("?", "dim"))
        line = Text("  ")
        line.append(icon, style=style)
        line.append(f" {name}", style="component" if status == "ok" else style)
        if detail:
            line.append(f"  {detail}", style="dim")
        self._output(line)

    def summary(self, stats: dict) -> None:
        providers = stats.get("providers", [])
        self.show_summary(
            providers=providers,
            tools_count=stats.get("tools", 0),
            feeds_count=stats.get("feeds", 0),
            monitors_count=stats.get("monitors", 0),
            storage=stats.get("storage", ""),
            web_url=stats.get("web_url", ""),
            skills_count=stats.get("skills", 0),
        )

    def show_summary(
        self,
        providers: list[str],
        tools_count: int,
        feeds_count: int,
        monitors_count: int,
        storage: str,
        web_url: str,
        skills_count: int = 0,
    ) -> None:
        table = Table(title="NEXUS System", border_style="cyan", show_header=False, box=None, padding=(0, 1))
        table.add_column(justify="right", style="dim")
        table.add_column()

        table.add_row("providers", Text(", ".join(providers) if providers else "none", style="provider"))
        table.add_row("tools", Text(str(tools_count), style="number"))
        table.add_row("skills", Text(str(skills_count), style="number"))
        table.add_row("feeds", Text(str(feeds_count), style="number"))
        table.add_row("monitors", Text(str(monitors_count), style="number"))
        table.add_row("storage", Text(storage, style="dim"))
        table.add_row("web", Text(web_url, style="url"))

        self._output(table)
        self._output(Text("  ⚡ NEXUS online", style="bold cyan"))

    def shutdown(self) -> None:
        self._output(Text("  ⏻ NEXUS offline", style="dim"))
