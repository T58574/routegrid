import asyncio
import logging
import psutil

logger = logging.getLogger(__name__)


async def get_system_info() -> str:
    """Get current system info: CPU, RAM, disk usage, running processes."""

    def _collect() -> str:
        cpu_percent = psutil.cpu_percent(interval=1)
        mem = psutil.virtual_memory()

        # Collect disk usage for all partitions
        disk_lines = []
        for part in psutil.disk_partitions():
            try:
                usage = psutil.disk_usage(part.mountpoint)
                disk_lines.append(
                    f"Disk {part.mountpoint} {usage.percent}% ({usage.used // (1024**3)}GB / {usage.total // (1024**3)}GB)"
                )
            except (PermissionError, OSError):
                continue

        # Top processes by memory
        procs = []
        for p in psutil.process_iter(["name", "memory_percent", "cpu_percent"]):
            try:
                info = p.info
                if info["memory_percent"] and info["memory_percent"] > 0.5:
                    procs.append(info)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        procs.sort(key=lambda x: x["memory_percent"] or 0, reverse=True)
        top_procs = procs[:10]

        lines = [
            f"CPU: {cpu_percent}%",
            f"RAM: {mem.percent}% ({mem.used // (1024**3)}GB / {mem.total // (1024**3)}GB)",
        ]
        lines.extend(disk_lines)
        lines.append("")
        lines.append("Top processes by RAM:")
        for p in top_procs:
            lines.append(f"  {p['name']}: RAM {p['memory_percent']:.1f}%, CPU {p['cpu_percent']:.1f}%")

        return "\n".join(lines)

    return await asyncio.to_thread(_collect)


async def list_running_apps() -> str:
    """List currently running visible applications."""

    def _collect() -> str:
        apps = set()
        for p in psutil.process_iter(["name"]):
            try:
                name = p.info["name"]
                if name and not name.startswith("svchost"):
                    apps.add(name)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        return "\n".join(sorted(apps))

    return await asyncio.to_thread(_collect)


def get_tool_definitions() -> list[dict]:
    return [
        {
            "name": "get_system_info",
            "description": "Get current system information: CPU usage, RAM usage, disk space, and top processes.",
            "parameters": {"type": "object", "properties": {}},
            "func": get_system_info,
        },
        {
            "name": "list_running_apps",
            "description": "List all currently running applications/processes.",
            "parameters": {"type": "object", "properties": {}},
            "func": list_running_apps,
        },
    ]
