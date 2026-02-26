import asyncio
import logging
import os
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

# Safe directories — only allow operations within these
_SAFE_DIRS = ["Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music"]
_USER_HOME = Path.home()


def _validate_path(path_str: str) -> Path:
    """Validate that path is inside one of the safe directories.

    Returns resolved Path or raises ValueError.
    """
    p = Path(path_str).expanduser()

    # If relative — treat as relative to user home
    if not p.is_absolute():
        p = _USER_HOME / p

    try:
        p = p.resolve()
    except (OSError, ValueError) as e:
        raise ValueError(f"Cannot resolve path '{path_str}': {e}")

    # Check that path is inside one of the safe directories
    for safe_dir in _SAFE_DIRS:
        try:
            safe_path = (_USER_HOME / safe_dir).resolve()
        except (OSError, ValueError):
            continue
        try:
            p.relative_to(safe_path)
            return p
        except ValueError:
            continue

    allowed = ", ".join(_SAFE_DIRS)
    raise ValueError(
        f"Path '{path_str}' outside safe directories ({allowed})"
    )


async def create_file(path: str, content: str = "") -> str:
    """Create a file with optional content."""

    def _work() -> str:
        target = _validate_path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return f"File created: {target}"

    return await asyncio.to_thread(_work)


async def create_folder(path: str) -> str:
    """Create a folder (including parent directories)."""

    def _work() -> str:
        target = _validate_path(path)
        target.mkdir(parents=True, exist_ok=True)
        return f"Directory created: {target}"

    return await asyncio.to_thread(_work)


async def delete_file(path: str) -> str:
    """Delete a file."""

    def _work() -> str:
        target = _validate_path(path)
        if not target.exists():
            return f"File not found: {target}"
        if not target.is_file():
            return f"Not a file: {target}"
        target.unlink()
        return f"File deleted: {target}"

    return await asyncio.to_thread(_work)


async def delete_folder(path: str) -> str:
    """Delete a folder recursively."""

    def _work() -> str:
        target = _validate_path(path)
        if not target.exists():
            return f"Directory not found: {target}"
        if not target.is_dir():
            return f"Not a directory: {target}"
        shutil.rmtree(target)
        return f"Directory deleted: {target}"

    return await asyncio.to_thread(_work)


async def rename(old_path: str, new_path: str) -> str:
    """Rename or move a file/folder."""

    def _work() -> str:
        source = _validate_path(old_path)
        destination = _validate_path(new_path)
        if not source.exists():
            return f"Not found: {source}"
        source.rename(destination)
        return f"Renamed: {source} -> {destination}"

    return await asyncio.to_thread(_work)


async def copy_file(source: str, destination: str) -> str:
    """Copy a file."""

    def _work() -> str:
        src = _validate_path(source)
        dst = _validate_path(destination)
        if not src.exists():
            return f"File not found: {src}"
        if not src.is_file():
            return f"Not a file: {src}"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        return f"Copied: {src} -> {dst}"

    return await asyncio.to_thread(_work)


def _format_size(size_bytes: int) -> str:
    """Format bytes to human-readable size."""
    for unit in ("B", "KB", "MB", "GB"):
        if size_bytes < 1024:
            return f"{size_bytes:.1f} {unit}"
        size_bytes /= 1024
    return f"{size_bytes:.1f} TB"


async def list_directory(path: str) -> str:
    """List directory contents with sizes."""

    def _work() -> str:
        target = _validate_path(path)
        if not target.exists():
            return f"Path not found: {target}"
        if not target.is_dir():
            return f"Not a directory: {target}"

        entries = sorted(target.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower()))
        if not entries:
            return f"Directory empty: {target}"

        lines = [f"Contents of {target} ({len(entries)} items):"]
        for entry in entries:
            if entry.is_dir():
                # Count items inside
                try:
                    count = len(list(entry.iterdir()))
                except PermissionError:
                    count = "?"
                lines.append(f"  [dir] {entry.name}/ ({count} items)")
            else:
                size = _format_size(entry.stat().st_size)
                lines.append(f"  [file]  {entry.name} ({size})")
        return "\n".join(lines)

    return await asyncio.to_thread(_work)


_SENSITIVE_PATTERNS = [
    ".env", ".ssh", ".gnupg", ".aws/credentials", ".docker/config.json",
    ".git/config", "id_rsa", "id_ed25519", ".pem", ".key",
]
_SENSITIVE_DIRS = [
    "system32\\config", "system32/config",
]


def _is_sensitive_path(p: Path) -> bool:
    """Check if path points to a sensitive file."""
    path_lower = str(p).lower()
    name_lower = p.name.lower()
    # Block exact sensitive filenames
    if name_lower in (".env", ".env.local", ".env.production"):
        return True
    # Block sensitive patterns in path
    for pattern in _SENSITIVE_PATTERNS:
        if pattern.lower() in path_lower:
            return True
    for d in _SENSITIVE_DIRS:
        if d in path_lower:
            return True
    return False


async def read_file(path: str, offset: int = 0, limit: int = 200) -> str:
    """Read a file's text content with line numbers. Blocks sensitive files (.env, SSH keys, etc.)."""

    def _work() -> str:
        p = Path(path).expanduser()
        if not p.is_absolute():
            p = _USER_HOME / p
        try:
            p = p.resolve()
        except (OSError, ValueError) as e:
            return f"Cannot resolve path '{path}': {e}"
        if _is_sensitive_path(p):
            return f"Access denied: '{p.name}' is a sensitive file (credentials/keys). Cannot read."
        if not p.exists():
            return f"File not found: {p}"
        if not p.is_file():
            return f"Not a file: {p}"
        try:
            all_lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except Exception as e:
            return f"Cannot read file: {e}"

        total = len(all_lines)
        start = max(0, offset)
        end = start + limit
        selected = all_lines[start:end]

        numbered = []
        for i, line in enumerate(selected, start=start + 1):
            numbered.append(f"{i:>6}\t{line}")

        result = "\n".join(numbered)
        if end < total:
            result += f"\n\n[... showing lines {start + 1}-{end} of {total} total]"
        elif start > 0:
            result += f"\n\n[... showing lines {start + 1}-{min(end, total)} of {total} total]"
        return result

    return await asyncio.to_thread(_work)


def get_tool_definitions() -> list[dict]:
    """Return tool definitions for registration."""
    return [
        {
            "name": "create_file",
            "description": (
                "Create a new file at the specified path with optional content. "
                "Only works within safe directories: Desktop, Documents, Downloads, Pictures, Videos, Music. "
                "All file operations are restricted to these directories."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "File path (absolute or relative to user home)",
                    },
                    "content": {
                        "type": "string",
                        "description": "File content (empty by default)",
                    },
                },
                "required": ["path"],
            },
            "func": create_file,
        },
        {
            "name": "create_folder",
            "description": "Create a new folder (with parent directories if needed). Restricted to safe user directories.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Folder path (absolute or relative to user home)",
                    },
                },
                "required": ["path"],
            },
            "func": create_folder,
        },
        {
            "name": "delete_file",
            "description": "Delete a file. Restricted to safe user directories.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "File path to delete",
                    },
                },
                "required": ["path"],
            },
            "func": delete_file,
        },
        {
            "name": "delete_folder",
            "description": "Delete a folder and all its contents recursively. Restricted to safe user directories.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Folder path to delete",
                    },
                },
                "required": ["path"],
            },
            "func": delete_folder,
        },
        {
            "name": "rename",
            "description": "Rename or move a file/folder. Restricted to safe user directories.",
            "parameters": {
                "type": "object",
                "properties": {
                    "old_path": {
                        "type": "string",
                        "description": "Current path of the file/folder",
                    },
                    "new_path": {
                        "type": "string",
                        "description": "New path for the file/folder",
                    },
                },
                "required": ["old_path", "new_path"],
            },
            "func": rename,
        },
        {
            "name": "copy_file",
            "description": "Copy a file from source to destination. Restricted to safe user directories.",
            "parameters": {
                "type": "object",
                "properties": {
                    "source": {
                        "type": "string",
                        "description": "Source file path",
                    },
                    "destination": {
                        "type": "string",
                        "description": "Destination file path",
                    },
                },
                "required": ["source", "destination"],
            },
            "func": copy_file,
        },
        {
            "name": "list_directory",
            "description": "List contents of a directory with file sizes and folder item counts. Restricted to safe user directories.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Directory path to list",
                    },
                },
                "required": ["path"],
            },
            "func": list_directory,
        },
        {
            "name": "read_file",
            "description": (
                "Read text content of a file with line numbers. "
                "Can read files outside safe directories, but blocks sensitive files (.env, SSH keys, credentials). "
                "Use offset and limit to read specific portions of large files."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "File path (absolute or relative to user home)",
                    },
                    "offset": {
                        "type": "integer",
                        "description": "Start reading from this line (0-based, default 0)",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Number of lines to return (default 200)",
                    },
                },
                "required": ["path"],
            },
            "func": read_file,
        },
    ]
