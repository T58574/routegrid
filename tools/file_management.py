"""File tools — read, edit, create, delete, list project files."""

import asyncio
import logging
import shutil
from pathlib import Path

logger = logging.getLogger(__name__)

# Safe directories — only allow operations within these
_SAFE_DIRS = ["Desktop", "Documents", "Downloads", "Pictures", "Videos", "Music"]
_USER_HOME = Path.home()
_PROJECT_ROOT = Path(__file__).resolve().parent.parent

# ── Workspace (set dynamically when user picks a working project) ──
_workspace_root: Path | None = None


def set_workspace(path: str) -> None:
    """Set the active workspace root. Called when user selects a working project."""
    global _workspace_root
    if path:
        _workspace_root = Path(path).resolve()
        logger.info(f"File tools workspace set: {_workspace_root}")
    else:
        _workspace_root = None
        logger.info("File tools workspace cleared")


def get_workspace() -> str:
    """Return current workspace root or empty string."""
    return str(_workspace_root) if _workspace_root else ""


def _validate_path(path_str: str) -> Path:
    """Validate that path is inside workspace, project root, or safe directories.

    Returns resolved Path or raises ValueError.
    """
    p = Path(path_str).expanduser()

    # If relative — resolve to workspace (if set), then project root, then user home
    if not p.is_absolute():
        if _workspace_root and _workspace_root.is_dir():
            p = _workspace_root / p
        elif (_PROJECT_ROOT / p).parent.exists():
            p = _PROJECT_ROOT / p
        else:
            p = _USER_HOME / p

    try:
        p = p.resolve()
    except (OSError, ValueError) as e:
        raise ValueError(f"Cannot resolve path '{path_str}': {e}")

    # Allow workspace directory
    if _workspace_root:
        try:
            p.relative_to(_workspace_root)
            return p
        except ValueError:
            pass

    # Allow project root (NEXUS itself)
    try:
        p.relative_to(_PROJECT_ROOT)
        return p
    except ValueError:
        pass

    # Allow safe user directories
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

    allowed_parts = []
    if _workspace_root:
        allowed_parts.append(f"workspace ({_workspace_root})")
    allowed_parts.append(f"project ({_PROJECT_ROOT})")
    allowed_parts.extend(_SAFE_DIRS)
    allowed = ", ".join(allowed_parts)
    raise ValueError(f"Path '{path_str}' outside allowed directories ({allowed})")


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

        entries = sorted(
            target.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower())
        )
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
    ".env",
    ".ssh",
    ".gnupg",
    ".aws/credentials",
    ".docker/config.json",
    ".git/config",
    "id_rsa",
    "id_ed25519",
    ".pem",
    ".key",
]
_SENSITIVE_DIRS = [
    "system32\\config",
    "system32/config",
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
            # Resolve relative paths: workspace → project root → user home
            if _workspace_root and _workspace_root.is_dir():
                candidate = _workspace_root / p
                if candidate.exists():
                    p = candidate
                elif (_PROJECT_ROOT / p).exists():
                    p = _PROJECT_ROOT / p
                else:
                    p = candidate  # default to workspace even if not found yet
            elif (_PROJECT_ROOT / p).exists():
                p = _PROJECT_ROOT / p
            else:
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
        start = max(0, offset if offset is not None else 0)
        end = start + (limit if limit is not None else 200)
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


def _validate_edit_path(path_str: str) -> Path:
    """Validate path for edit_file: allows workspace, project dir, and safe dirs. Blocks sensitive files."""
    p = Path(path_str).expanduser()
    if not p.is_absolute():
        # Relative paths: workspace first (if set), then project root
        if _workspace_root and _workspace_root.is_dir():
            p = _workspace_root / p
        else:
            p = _PROJECT_ROOT / p
    try:
        p = p.resolve()
    except (OSError, ValueError) as e:
        raise ValueError(f"Cannot resolve path '{path_str}': {e}")

    # Allow workspace directory
    if _workspace_root:
        try:
            p.relative_to(_workspace_root)
            if _is_sensitive_path(p):
                raise ValueError(f"Cannot edit sensitive file: {p.name}")
            return p
        except ValueError as e:
            if "sensitive" in str(e).lower():
                raise

    # Allow project root (NEXUS itself)
    try:
        p.relative_to(_PROJECT_ROOT)
        if _is_sensitive_path(p):
            raise ValueError(f"Cannot edit sensitive file: {p.name}")
        return p
    except ValueError as e:
        if "sensitive" in str(e).lower():
            raise

    # Allow safe dirs
    for safe_dir in _SAFE_DIRS:
        try:
            safe_path = (_USER_HOME / safe_dir).resolve()
            p.relative_to(safe_path)
            if _is_sensitive_path(p):
                raise ValueError(f"Cannot edit sensitive file: {p.name}")
            return p
        except ValueError as e:
            if "sensitive" in str(e).lower():
                raise
            continue

    allowed_parts = []
    if _workspace_root:
        allowed_parts.append(f"workspace ({_workspace_root})")
    allowed_parts.append(f"project root ({_PROJECT_ROOT})")
    allowed_parts.extend(_SAFE_DIRS)
    allowed = ", ".join(allowed_parts)
    raise ValueError(f"Path '{path_str}' outside allowed directories ({allowed})")


async def edit_file(path: str, old_text: str = "", new_text: str = "", **kwargs) -> str:
    """Find-and-replace in a file. If old_text is empty and file doesn't exist, create it."""
    # Normalize common parameter aliases from LLMs that hallucinate wrong names
    if not old_text and "find" in kwargs:
        old_text = kwargs["find"]
    if not old_text and "search" in kwargs:
        old_text = kwargs["search"]
    if not old_text and "old" in kwargs:
        old_text = kwargs["old"]
    if not new_text and "replace" in kwargs:
        new_text = kwargs["replace"]
    if not new_text and "replacement" in kwargs:
        new_text = kwargs["replacement"]
    if not new_text and "new" in kwargs:
        new_text = kwargs["new"]

    def _work() -> str:
        target = _validate_edit_path(path)

        # Create mode: empty old_text + file doesn't exist
        if not old_text and not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(new_text, encoding="utf-8")
            return f"File created: {target} ({len(new_text)} chars)"

        if not target.exists():
            return f"File not found: {target}"
        if not target.is_file():
            return f"Not a file: {target}"

        content = target.read_text(encoding="utf-8")

        if not old_text:
            return "Error: old_text is empty but file already exists. Provide text to replace."

        # Guard: reject full-file replacement (old_text covers >40% of file)
        if len(content) > 200 and len(old_text) / len(content) > 0.4:
            pct = int(len(old_text) / len(content) * 100)
            return (
                f"Error: old_text covers {pct}% of {target.name} — this is a full rewrite, not a targeted edit. "
                f"Break your changes into smaller edits: pass only the specific 5-30 line fragment you want to change. "
                f"Call edit_file multiple times for multiple changes."
            )

        count = content.count(old_text)
        if count == 0:
            # Show a snippet to help debug
            snippet = content[:300].replace("\n", "\\n")
            return f"Error: old_text not found in {target.name}. File starts with: {snippet}"
        if count > 1:
            return f"Error: old_text found {count} times in {target.name}. Must match exactly once — provide more context."

        new_content = content.replace(old_text, new_text, 1)
        target.write_text(new_content, encoding="utf-8")

        lines_before = content.count("\n")
        lines_after = new_content.count("\n")
        diff = lines_after - lines_before
        diff_str = f" ({'+' if diff > 0 else ''}{diff} lines)" if diff != 0 else ""
        return f"Edited {target.name}: replaced {len(old_text)} chars → {len(new_text)} chars{diff_str}"

    return await asyncio.to_thread(_work)


_TREE_EXCLUDE = {
    "__pycache__",
    ".git",
    "node_modules",
    ".venv",
    "venv",
    ".env",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    "dist",
    "build",
    "*.egg-info",
}


async def list_project(path: str = "", depth: int = 2) -> str:
    """List project directory tree. Uses workspace if set, otherwise NEXUS project root."""

    def _work() -> str:
        # Use workspace if set, otherwise NEXUS project root
        effective_root = (
            _workspace_root
            if _workspace_root and _workspace_root.is_dir()
            else _PROJECT_ROOT
        )
        root = effective_root / path if path else effective_root
        try:
            root = root.resolve()
        except (OSError, ValueError) as e:
            return f"Cannot resolve path: {e}"

        # Ensure within effective project root
        try:
            root.relative_to(effective_root)
        except ValueError:
            return f"Path outside project root: {root}"

        if not root.exists():
            return f"Path not found: {root}"
        if not root.is_dir():
            return f"Not a directory: {root}"

        depth_clamped = max(1, min(4, depth))
        label = effective_root.name
        lines = [f"Project: {label}/{'  (' + path + ')' if path else ''}"]
        _tree_walk(root, "", depth_clamped, 0, lines)
        return "\n".join(lines)

    return await asyncio.to_thread(_work)


def _tree_walk(
    directory: Path, prefix: str, max_depth: int, current_depth: int, lines: list[str]
):
    """Recursive tree builder with exclusions."""
    if current_depth >= max_depth:
        return

    try:
        entries = sorted(
            directory.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower())
        )
    except PermissionError:
        lines.append(f"{prefix}[permission denied]")
        return

    # Filter excluded
    filtered = []
    for entry in entries:
        name = entry.name
        if name in _TREE_EXCLUDE:
            continue
        if name.startswith(".") and name != ".env.example":
            continue
        filtered.append(entry)

    for i, entry in enumerate(filtered):
        is_last = i == len(filtered) - 1
        connector = "└── " if is_last else "├── "
        if entry.is_dir():
            try:
                child_count = sum(
                    1
                    for c in entry.iterdir()
                    if c.name not in _TREE_EXCLUDE and not c.name.startswith(".")
                )
            except PermissionError:
                child_count = "?"
            lines.append(f"{prefix}{connector}{entry.name}/ ({child_count})")
            extension = "    " if is_last else "│   "
            _tree_walk(entry, prefix + extension, max_depth, current_depth + 1, lines)
        else:
            size = _format_size(entry.stat().st_size)
            lines.append(f"{prefix}{connector}{entry.name} ({size})")


async def search_files(query: str, path: str = "", max_results: int = 20) -> str:
    """Search for text in project files (grep-like)."""
    import re

    workspace = get_workspace()
    base = Path(workspace) if workspace else _PROJECT_ROOT
    if path:
        base = _validate_path(path)
        if not base.is_dir():
            return f"Error: '{path}' is not a directory"

    SKIP_DIRS = {
        "__pycache__",
        ".git",
        "node_modules",
        ".venv",
        "venv",
        ".mypy_cache",
        ".pytest_cache",
        "logs",
        ".nexus",
    }
    SKIP_EXTS = {
        ".pyc",
        ".pyo",
        ".so",
        ".dll",
        ".exe",
        ".bin",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".ico",
        ".svg",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
        ".db",
        ".sqlite",
        ".sqlite3",
        ".zip",
        ".tar",
        ".gz",
        ".7z",
    }

    try:
        pattern = re.compile(query, re.IGNORECASE)
    except re.error:
        pattern = re.compile(re.escape(query), re.IGNORECASE)

    matches = []
    for fp in base.rglob("*"):
        if not fp.is_file():
            continue
        if any(part in SKIP_DIRS for part in fp.parts):
            continue
        if fp.suffix.lower() in SKIP_EXTS:
            continue
        try:
            text = fp.read_text(encoding="utf-8", errors="ignore")
        except (OSError, PermissionError):
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if pattern.search(line):
                rel = (
                    fp.relative_to(_PROJECT_ROOT)
                    if fp.is_relative_to(_PROJECT_ROOT)
                    else fp
                )
                matches.append(f"{rel}:{i}: {line.strip()[:120]}")
                if len(matches) >= max_results:
                    break
        if len(matches) >= max_results:
            break

    if not matches:
        return f"No matches found for '{query}'"
    return f"Found {len(matches)} match(es):\n" + "\n".join(matches)


def get_tool_definitions() -> list[dict]:
    """Return tool definitions for registration."""
    return [
        {
            "name": "create_file",
            "description": (
                "Create a new file at the specified path with optional content. "
                "Works within active workspace (if set), project root, or safe user directories. "
                "Relative paths resolve to workspace first."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "File path (absolute, or relative to active workspace/project root)",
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
            "description": "Create a new folder (with parent directories if needed). Works within workspace, project root, or safe user directories.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Folder path (absolute, or relative to active workspace/project root)",
                    },
                },
                "required": ["path"],
            },
            "func": create_folder,
        },
        {
            "name": "delete_file",
            "description": "Delete a file. Works within workspace, project root, or safe user directories.",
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
            "description": "Delete a folder and all its contents recursively. Works within workspace, project root, or safe user directories.",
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
            "description": "Rename or move a file/folder. Works within workspace, project root, or safe user directories.",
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
            "description": "Copy a file from source to destination. Works within workspace, project root, or safe user directories.",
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
            "description": "List contents of a directory with file sizes and folder item counts. Works within workspace, project root, or safe user directories.",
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
                "Relative paths resolve to active workspace first, then project root. "
                "Blocks sensitive files (.env, SSH keys, credentials). "
                "Use offset and limit to read specific portions of large files."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "File path (absolute, or relative to active workspace/project root)",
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
        {
            "name": "edit_file",
            "description": (
                "SURGICAL find-and-replace editor. old_text must match exactly once in the file. "
                "IMPORTANT: old_text must be a SMALL fragment (5-30 lines) — never the whole file. "
                "For multiple changes, call edit_file several times with different small fragments. "
                "Relative paths resolve to active workspace first, then project root. Blocks sensitive files. "
                "To create a new file: set old_text to empty string and path to a non-existing file."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "File path (absolute, or relative to active workspace/project root)",
                    },
                    "old_text": {
                        "type": "string",
                        "description": "Small exact fragment to find (5-30 lines, must match once). NEVER pass the entire file. Empty string = create new file",
                    },
                    "new_text": {
                        "type": "string",
                        "description": "Replacement text for the matched fragment",
                    },
                },
                "required": ["path", "old_text", "new_text"],
            },
            "func": edit_file,
        },
        {
            "name": "list_project",
            "description": (
                "Show the project directory tree of the active workspace (or NEXUS if no workspace set). "
                "Use path to focus on a subdirectory. "
                "Excludes __pycache__, .git, node_modules, .venv, hidden files."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Subdirectory to list (relative to project root, empty = root)",
                    },
                    "depth": {
                        "type": "integer",
                        "description": "Tree depth 1-4 (default 2)",
                    },
                },
                "required": [],
            },
            "func": list_project,
        },
    ]
