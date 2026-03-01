"""MCP Factory — scaffold, deploy, and manage custom MCP servers for NEXUS."""

import ast
import asyncio
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import threading

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from mcp_client.installer import add_server_to_yaml, remove_server_from_yaml
from providers.base import TaskType, Message

logger = logging.getLogger(__name__)

_router = None


def set_router_ref(router) -> None:
    global _router
    _router = router

SERVERS_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "mcp_servers")
REGISTRY_PATH = os.path.join(SERVERS_DIR, "_registry.json")
NAME_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
TOOL_NAME_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
PIP_INSTALL_TIMEOUT = 30
RUNTIME_VALIDATION_TIMEOUT = 10

# Packages that are part of Python stdlib or already available in the NEXUS env.
# These should never be pip-installed.
_STDLIB_AND_BUILTIN = frozenset({
    "abc", "argparse", "ast", "asyncio", "base64", "bisect", "builtins",
    "calendar", "cmath", "collections", "contextlib", "copy", "csv",
    "dataclasses", "datetime", "decimal", "difflib", "dis", "enum",
    "errno", "fnmatch", "fractions", "functools", "getpass", "glob",
    "gzip", "hashlib", "heapq", "hmac", "html", "http", "importlib",
    "inspect", "io", "itertools", "json", "keyword", "linecache",
    "locale", "logging", "lzma", "math", "mimetypes", "multiprocessing",
    "numbers", "operator", "os", "pathlib", "pickle", "platform",
    "pprint", "queue", "random", "re", "secrets", "shlex", "shutil",
    "signal", "socket", "sqlite3", "ssl", "stat", "statistics",
    "string", "struct", "subprocess", "sys", "tempfile", "textwrap",
    "threading", "time", "timeit", "traceback", "types", "typing",
    "unittest", "urllib", "uuid", "venv", "warnings", "weakref",
    "xml", "zipfile", "zlib",
    # Already in NEXUS env (always available)
    "mcp", "fastmcp",
})

# File that tracks the hash of the last successfully installed requirements
# per server, so we skip redundant pip install on restarts.
_INSTALLED_CACHE_FILE = os.path.join(SERVERS_DIR, "_pip_cache.json")


# ---------------------------------------------------------------------------
# Registry (tracks custom servers metadata)
# ---------------------------------------------------------------------------

def _load_registry() -> dict:
    if os.path.exists(REGISTRY_PATH):
        with open(REGISTRY_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def _save_registry(data: dict):
    os.makedirs(SERVERS_DIR, exist_ok=True)
    with open(REGISTRY_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Pip dependency management
# ---------------------------------------------------------------------------

def _load_pip_cache() -> dict:
    """Load the pip install cache (maps server name -> requirements hash)."""
    if os.path.exists(_INSTALLED_CACHE_FILE):
        try:
            with open(_INSTALLED_CACHE_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def _save_pip_cache(cache: dict):
    """Persist the pip install cache."""
    os.makedirs(SERVERS_DIR, exist_ok=True)
    with open(_INSTALLED_CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(cache, f, indent=2, ensure_ascii=False)


def _requirements_hash(requirements: list[str]) -> str:
    """Deterministic hash of a sorted requirements list for caching."""
    normalized = sorted(req.strip().lower() for req in requirements if req.strip())
    return hashlib.sha256("|".join(normalized).encode()).hexdigest()[:16]


def _detect_requirements_from_code(server_py: str) -> list[str]:
    """Parse server.py AST and detect third-party imports that may need pip install.

    Returns a list of top-level package names that are not in stdlib/builtins.
    """
    if not os.path.exists(server_py):
        return []
    try:
        with open(server_py, "r", encoding="utf-8") as f:
            source = f.read()
        tree = ast.parse(source, filename=server_py)
    except (SyntaxError, OSError) as e:
        logger.debug("_detect_requirements_from_code: cannot parse %s — %s", server_py, e)
        return []

    top_level_imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top_level_imports.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                top_level_imports.add(node.module.split(".")[0])

    # Filter out stdlib and known built-in packages
    third_party = sorted(
        pkg for pkg in top_level_imports
        if pkg.lower() not in _STDLIB_AND_BUILTIN
    )
    return third_party


def get_server_requirements(name: str) -> list[str]:
    """Get effective requirements for a server: explicit from registry + auto-detected.

    Explicit requirements from the registry take priority.  Auto-detected
    imports are appended only if not already covered.
    """
    registry = _load_registry()
    info = registry.get(name, {})
    explicit = list(info.get("requirements", []))

    server_py = os.path.join(SERVERS_DIR, name, "server.py")
    detected = _detect_requirements_from_code(server_py)

    # Merge: explicit requirements first, then detected ones not already covered
    explicit_names = {r.split("==")[0].split(">=")[0].split("<=")[0].split("[")[0].strip().lower()
                      for r in explicit}
    for pkg in detected:
        if pkg.lower() not in explicit_names:
            explicit.append(pkg)

    return explicit


async def install_requirements(name: str, requirements: list[str] | None = None) -> tuple[bool, str]:
    """Install pip dependencies for a server.

    Args:
        name: Server name.
        requirements: Explicit list, or None to auto-detect from registry + code.

    Returns:
        (success, message) — on success message describes what was installed,
        on failure message contains the pip error output.
    """
    if requirements is None:
        requirements = get_server_requirements(name)

    # Nothing to install
    if not requirements:
        logger.debug("install_requirements: '%s' — no requirements, skipping", name)
        return True, ""

    # Check cache — skip if the exact same set was already installed
    req_hash = _requirements_hash(requirements)
    cache = _load_pip_cache()
    if cache.get(name) == req_hash:
        logger.info("install_requirements: '%s' — requirements unchanged (cached), skipping", name)
        return True, f"Dependencies already installed (cached): {', '.join(requirements)}"

    logger.info("install_requirements: '%s' — installing %s", name, requirements)

    cmd = [
        sys.executable, "-m", "pip", "install",
        "--quiet",
        "--disable-pip-version-check",
    ] + requirements

    def _run_pip():
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=PIP_INSTALL_TIMEOUT,
        )

    try:
        result = await asyncio.to_thread(_run_pip)
    except subprocess.TimeoutExpired:
        msg = f"pip install timed out after {PIP_INSTALL_TIMEOUT}s for: {', '.join(requirements)}"
        logger.error("install_requirements: '%s' — %s", name, msg)
        return False, msg
    except Exception as e:
        msg = f"pip install failed to run: {e}"
        logger.error("install_requirements: '%s' — %s", name, msg)
        return False, msg

    if result.returncode != 0:
        error_output = result.stderr.strip() or result.stdout.strip()
        msg = f"pip install failed (exit {result.returncode}): {error_output}"
        logger.error("install_requirements: '%s' — %s", name, msg)
        return False, msg

    # Update cache on success
    cache[name] = req_hash
    _save_pip_cache(cache)

    logger.info("install_requirements: '%s' — success", name)
    return True, f"Installed: {', '.join(requirements)}"


def update_server_requirements(name: str, requirements: list[str]) -> str:
    """Update the explicit requirements list in the registry for a server."""
    registry = _load_registry()
    if name not in registry:
        return f"Error: server '{name}' not found."
    registry[name]["requirements"] = requirements
    _save_registry(registry)
    logger.info("update_server_requirements: '%s' set to %s", name, requirements)
    return f"Requirements for '{name}' updated: {', '.join(requirements) if requirements else '(none)'}"


def invalidate_pip_cache(name: str):
    """Remove pip cache entry for a server so next deploy re-installs."""
    cache = _load_pip_cache()
    if name in cache:
        del cache[name]
        _save_pip_cache(cache)


# ---------------------------------------------------------------------------
# Code generation
# ---------------------------------------------------------------------------

def _generate_server_code(name: str, description: str, tool_names: list[str]) -> str:
    """Generate a minimal MCP server using FastMCP."""
    tool_blocks = []
    for tn in tool_names:
        tool_blocks.append(
            f"@mcp.tool()\n"
            f"def {tn}(input: str = \"\") -> str:\n"
            f"    \"\"\"{tn} — TODO: add description.\"\"\"\n"
            f"    # TODO: implement\n"
            f"    return \"Not implemented yet\""
        )

    tools_code = "\n\n\n".join(tool_blocks)

    return (
        f'"""{name} — {description}\n'
        f"\n"
        f"Generated by NEXUS MCP Factory.\n"
        f'"""\n'
        f"from mcp.server.fastmcp import FastMCP\n"
        f"\n"
        f'mcp = FastMCP("{name}")\n'
        f"\n"
        f"\n"
        f"{tools_code}\n"
        f"\n"
        f"\n"
        f'if __name__ == "__main__":\n'
        f"    mcp.run()\n"
    )


async def _generate_code_with_llm(name: str, description: str, tool_names: list[str]) -> str | None:
    if _router is None:
        return None
    selection = _router.select_provider(TaskType.CODING, prefer_light=True)
    if selection is None:
        return None
    provider, model = selection

    prompt = (
        f"Generate a complete Python MCP server using FastMCP.\n\n"
        f"Server name: {name}\n"
        f"Description: {description}\n"
        f"Tools to implement: {', '.join(tool_names)}\n\n"
        f"Requirements:\n"
        f"- Start with: from mcp.server.fastmcp import FastMCP\n"
        f"- Create: mcp = FastMCP(\"{name}\")\n"
        f"- Each tool is a function decorated with @mcp.tool()\n"
        f"- Each tool must have a clear docstring describing what it does\n"
        f"- Implement real logic where possible (file I/O, HTTP requests, data processing)\n"
        f"- For external APIs, use httpx or requests\n"
        f"- Handle errors gracefully, return informative error messages\n"
        f"- End with: if __name__ == \"__main__\": mcp.run()\n"
        f"- Output ONLY the Python code, no explanations\n\n"
        f"Return the complete server.py file."
    )

    try:
        result = await provider.complete(
            messages=[Message(role="user", content=prompt)],
            model=model,
        )
    except Exception as e:
        logger.warning("LLM code generation failed: %s", e)
        return None

    code = result.content.strip()

    # Strip markdown fences if present
    if code.startswith("```"):
        lines = code.splitlines()
        # Remove first line (```python or ```) and last line (```)
        start = 1
        end = len(lines)
        if lines[-1].strip() == "```":
            end -= 1
        code = "\n".join(lines[start:end]).strip()

    # Compile-check
    try:
        compile(code, "<llm>", "exec")
    except SyntaxError as e:
        logger.warning("LLM-generated code has syntax error: %s", e)
        return None

    return code


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def create_server(
    name: str,
    description: str,
    tools_csv: str,
    use_llm: bool = False,
    requirements_csv: str = "",
) -> str:
    """Scaffold a new custom MCP server.

    Args:
        name: Server name (lowercase, hyphens/underscores).
        description: What the server does.
        tools_csv: Comma-separated tool function names in snake_case.
        requirements_csv: Comma-separated pip package names (e.g. 'httpx,beautifulsoup4').
    """
    if not NAME_RE.match(name):
        return f"Error: invalid name '{name}'. Must start with letter, only [a-z0-9_-]."

    server_dir = os.path.join(SERVERS_DIR, name)
    if os.path.exists(server_dir):
        return f"Error: server '{name}' already exists at {server_dir}"

    tool_names = [t.strip() for t in tools_csv.split(",") if t.strip()]
    if not tool_names:
        return "Error: provide at least one tool name (comma-separated)"

    for tn in tool_names:
        if not TOOL_NAME_RE.match(tn):
            return f"Error: invalid tool name '{tn}'. Use snake_case (e.g. add_bookmark)."

    # Parse requirements
    requirements = [r.strip() for r in requirements_csv.split(",") if r.strip()] if requirements_csv else []

    os.makedirs(server_dir, exist_ok=True)

    code = None
    llm_used = False
    if use_llm:
        code = await _generate_code_with_llm(name, description, tool_names)
        if code:
            llm_used = True
        else:
            logger.info("create_server: LLM generation unavailable, falling back to stubs")
    if code is None:
        code = _generate_server_code(name, description, tool_names)

    server_py = os.path.join(server_dir, "server.py")
    with open(server_py, "w", encoding="utf-8") as f:
        f.write(code)

    registry = _load_registry()
    registry[name] = {
        "description": description,
        "tools": tool_names,
        "requirements": requirements,
        "deployed": False,
        "path": server_dir,
    }
    _save_registry(registry)

    source = "AI-generated" if llm_used else "stub (LLM unavailable)"
    req_info = f"\nRequirements: {', '.join(requirements)}" if requirements else ""
    return (
        f"Server '{name}' created at {server_py} [{source}]\n"
        f"Tools: {', '.join(tool_names)}{req_info}\n"
        f"Next: use read_file + edit_file to implement tool logic in server.py, "
        f"then mcp_factory(action='deploy', name='{name}') to connect."
    )


def list_servers() -> str:
    """List all custom MCP servers with status."""
    registry = _load_registry()
    if not registry:
        return "No custom MCP servers yet. Use mcp_factory(action='create') to scaffold one."

    lines = [f"Custom MCP servers ({len(registry)}):"]
    for name, info in registry.items():
        status = "LIVE" if info.get("deployed") else "draft"
        tools = ", ".join(info.get("tools", []))
        reqs = info.get("requirements", [])
        req_str = f" | requirements: {', '.join(reqs)}" if reqs else ""
        lines.append(f"  [{status}] {name} — {info.get('description', '')} | tools: {tools}{req_str}")
    return "\n".join(lines)


async def deploy_server(name: str, mcp_manager) -> str:
    """Deploy a custom MCP server: install deps + add to config + hot-connect to NEXUS."""
    registry = _load_registry()
    if name not in registry:
        return f"Error: server '{name}' not found. Use mcp_factory(action='list') to check."

    server_dir = os.path.join(SERVERS_DIR, name)
    server_py = os.path.join(server_dir, "server.py")
    if not os.path.exists(server_py):
        return f"Error: server.py not found at {server_py}"

    # ── Step 1: Install pip dependencies ──────────────────────────────────
    pip_ok, pip_msg = await install_requirements(name)
    if not pip_ok:
        return (
            f"Error: dependency installation failed for '{name}'.\n"
            f"{pip_msg}\n"
            f"Fix requirements and try again (mcp_factory action='deploy')."
        )

    yaml_name = f"custom-{name}"

    # Use sys.executable to ensure same Python environment as NEXUS
    config = {
        "transport": "stdio",
        "command": sys.executable,
        "args": [os.path.abspath(server_py)],
        "enabled": True,
    }

    # Register in mcp_servers.yaml
    add_server_to_yaml(yaml_name, config)

    # Hot-connect via MCPManager
    if mcp_manager:
        success, error = await mcp_manager.install_server(yaml_name, config)
        if not success:
            return (
                f"Server '{name}' saved to config but connect failed: {error}\n"
                f"Check server.py for syntax errors or missing imports."
            )

    registry[name]["deployed"] = True
    _save_registry(registry)

    deploy_msg = f"Server '{name}' deployed as 'custom-{name}' and connected to NEXUS."
    if pip_msg:
        deploy_msg += f"\n{pip_msg}"
    return deploy_msg


async def validate_server(name: str, runtime: bool = False) -> dict:
    """Validate a custom MCP server with optional runtime check.

    Args:
        name: Server name from the factory registry.
        runtime: If True, also run a full runtime validation:
                 start server -> list_tools -> verify response -> shutdown.

    Returns:
        dict with keys:
            ok (bool): Overall pass/fail.
            message (str): Human-readable summary.
            steps (list[dict]): Each step with {name, ok, detail}.
    """
    steps: list[dict] = []

    registry = _load_registry()
    if name not in registry:
        return {
            "ok": False,
            "message": f"Validation failed: server '{name}' not found.",
            "steps": [],
        }

    server_py = os.path.join(SERVERS_DIR, name, "server.py")
    if not os.path.exists(server_py):
        return {
            "ok": False,
            "message": f"Validation failed: server.py not found at {server_py}",
            "steps": [],
        }

    # ── Step 1: Syntax check ────────────────────────────────────────────
    try:
        with open(server_py, "r", encoding="utf-8") as f:
            code = f.read()
        compile(code, server_py, "exec")
        steps.append({"name": "syntax", "ok": True, "detail": "Syntax OK"})
    except SyntaxError as e:
        steps.append({"name": "syntax", "ok": False, "detail": f"Syntax error — {e}"})
        return {
            "ok": False,
            "message": f"Validation failed: syntax error — {e}",
            "steps": steps,
        }

    # ── Step 2: Import check ────────────────────────────────────────────
    import_script = (
        "import importlib.util; "
        f"spec = importlib.util.spec_from_file_location('test', r'{server_py}'); "
        "mod = importlib.util.module_from_spec(spec); "
        "spec.loader.exec_module(mod)"
    )

    def _run_import():
        return subprocess.run(
            [sys.executable, "-c", import_script],
            capture_output=True,
            text=True,
            timeout=10,
        )

    try:
        result = await asyncio.to_thread(_run_import)
        if result.returncode != 0:
            error = result.stderr.strip() or result.stdout.strip()
            steps.append({"name": "imports", "ok": False, "detail": f"Import error — {error}"})
            return {
                "ok": False,
                "message": f"Validation failed: import error — {error}",
                "steps": steps,
            }
        steps.append({"name": "imports", "ok": True, "detail": "Imports OK"})
    except Exception as e:
        steps.append({"name": "imports", "ok": False, "detail": f"Import check error — {e}"})
        return {
            "ok": False,
            "message": f"Validation failed: could not run import check — {e}",
            "steps": steps,
        }

    # ── Step 3 (optional): Runtime validation ───────────────────────────
    if runtime:
        runtime_result = await _runtime_validate(name, server_py)
        steps.extend(runtime_result["steps"])
        if not runtime_result["ok"]:
            return {
                "ok": False,
                "message": runtime_result["message"],
                "steps": steps,
            }

    # ── Build summary ───────────────────────────────────────────────────
    parts = [s["detail"] for s in steps if s["ok"]]
    summary = f"Validation passed: {', '.join(parts)}"

    logger.info("validate_server: '%s' passed (runtime=%s)", name, runtime)
    return {
        "ok": True,
        "message": summary,
        "steps": steps,
    }


# ---------------------------------------------------------------------------
# Runtime validation internals
# ---------------------------------------------------------------------------

class _StderrCapture:
    """Lightweight stderr capture for runtime validation.

    Creates an OS pipe so the MCP SDK can pass it as subprocess stderr=.
    A background thread reads lines from the pipe's read end.
    """

    MAX_LINES = 50

    def __init__(self):
        self._lines: list[str] = []
        self._read_fd, self._write_fd = os.pipe()
        self._thread: threading.Thread | None = None

    def fileno(self) -> int:
        return self._write_fd

    def write(self, s: str) -> int:
        stripped = s.rstrip("\n\r")
        if stripped:
            self._lines.append(stripped)
            if len(self._lines) > self.MAX_LINES:
                del self._lines[: len(self._lines) - self.MAX_LINES]
        return len(s)

    def flush(self) -> None:
        pass

    def start_reader(self):
        self._thread = threading.Thread(target=self._read_loop, daemon=True)
        self._thread.start()

    def _read_loop(self):
        try:
            with os.fdopen(self._read_fd, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    self.write(line)
        except OSError:
            pass

    def close(self):
        try:
            os.close(self._write_fd)
        except OSError:
            pass

    @property
    def output(self) -> list[str]:
        return list(self._lines)


async def _runtime_validate(name: str, server_py: str) -> dict:
    """Start the MCP server, send tools/list, verify response, shutdown.

    Returns dict with:
        ok (bool): True if runtime validation passed.
        message (str): Summary message.
        steps (list[dict]): Sub-steps of runtime validation.
    """
    steps: list[dict] = []
    abs_server_py = os.path.abspath(server_py)
    tools: list = []

    params = StdioServerParameters(
        command=sys.executable,
        args=[abs_server_py],
        env={**os.environ},
    )

    errlog = _StderrCapture()
    errlog.start_reader()

    transport_cm = None
    session_cm = None

    try:
        # ── Sub-step: Start server ──────────────────────────────────────
        try:
            transport_cm = stdio_client(params, errlog=errlog)
            read_stream, write_stream = await asyncio.wait_for(
                transport_cm.__aenter__(),
                timeout=RUNTIME_VALIDATION_TIMEOUT,
            )
            steps.append({"name": "server_start", "ok": True, "detail": "Server started"})
        except asyncio.TimeoutError:
            stderr_tail = errlog.output[-10:]
            detail = "Server did not start within timeout"
            if stderr_tail:
                detail += " | stderr: " + "; ".join(stderr_tail)
            steps.append({"name": "server_start", "ok": False, "detail": detail})
            return {"ok": False, "message": f"Runtime validation failed: {detail}", "steps": steps}
        except Exception as e:
            stderr_tail = errlog.output[-10:]
            detail = f"Server failed to start — {e}"
            if stderr_tail:
                detail += " | stderr: " + "; ".join(stderr_tail)
            steps.append({"name": "server_start", "ok": False, "detail": detail})
            return {"ok": False, "message": f"Runtime validation failed: {detail}", "steps": steps}

        # ── Sub-step: Initialize session ────────────────────────────────
        try:
            session_cm = ClientSession(read_stream, write_stream)
            session = await session_cm.__aenter__()
            await asyncio.wait_for(session.initialize(), timeout=RUNTIME_VALIDATION_TIMEOUT)
            steps.append({"name": "session_init", "ok": True, "detail": "Session initialized"})
        except asyncio.TimeoutError:
            steps.append({"name": "session_init", "ok": False,
                          "detail": "Session initialize() timed out"})
            return {"ok": False, "message": "Runtime validation failed: session init timed out",
                    "steps": steps}
        except Exception as e:
            steps.append({"name": "session_init", "ok": False,
                          "detail": f"Session init failed — {e}"})
            return {"ok": False, "message": f"Runtime validation failed: session init — {e}",
                    "steps": steps}

        # ── Sub-step: list_tools ────────────────────────────────────────
        try:
            result = await asyncio.wait_for(
                session.list_tools(), timeout=RUNTIME_VALIDATION_TIMEOUT
            )
            tools = result.tools
            steps.append({
                "name": "tools_list",
                "ok": True,
                "detail": f"tools/list returned {len(tools)} tool(s)",
            })
        except asyncio.TimeoutError:
            steps.append({"name": "tools_list", "ok": False,
                          "detail": "tools/list timed out"})
            return {"ok": False, "message": "Runtime validation failed: tools/list timed out",
                    "steps": steps}
        except Exception as e:
            steps.append({"name": "tools_list", "ok": False,
                          "detail": f"tools/list failed — {e}"})
            return {"ok": False, "message": f"Runtime validation failed: tools/list — {e}",
                    "steps": steps}

        # ── Sub-step: Verify tools response ─────────────────────────────
        if not tools:
            steps.append({"name": "tools_verify", "ok": False,
                          "detail": "Server returned 0 tools"})
            return {"ok": False, "message": "Runtime validation failed: server has no tools",
                    "steps": steps}

        issues = []
        tool_names = []
        for i, tool in enumerate(tools):
            t_name = getattr(tool, "name", None)
            t_desc = getattr(tool, "description", None)
            if not t_name:
                issues.append(f"Tool #{i}: missing name")
            else:
                tool_names.append(t_name)
            if not t_desc:
                issues.append(f"Tool '{t_name or f'#{i}'}': missing description")

        if issues:
            detail = f"Tool validation issues: {'; '.join(issues)}"
            steps.append({"name": "tools_verify", "ok": False, "detail": detail})
            return {"ok": False, "message": f"Runtime validation failed: {detail}",
                    "steps": steps}

        steps.append({
            "name": "tools_verify",
            "ok": True,
            "detail": f"All {len(tools)} tool(s) valid: {', '.join(tool_names)}",
        })

    finally:
        # ── Sub-step: Graceful shutdown ─────────────────────────────────
        shutdown_detail = "Server stopped"
        try:
            if session_cm:
                try:
                    await asyncio.wait_for(
                        session_cm.__aexit__(None, None, None), timeout=3.0
                    )
                except (asyncio.TimeoutError, Exception) as e:
                    logger.debug("runtime_validate: session exit error: %s", e)

            if transport_cm:
                try:
                    await asyncio.wait_for(
                        transport_cm.__aexit__(None, None, None), timeout=3.0
                    )
                except asyncio.TimeoutError:
                    shutdown_detail = "Server stopped (force-killed after timeout)"
                    logger.debug("runtime_validate: transport exit timed out, force-killing")
                except Exception as e:
                    logger.debug("runtime_validate: transport exit error: %s", e)
        except Exception as e:
            shutdown_detail = f"Shutdown error — {e}"
            logger.warning("runtime_validate: shutdown error: %s", e)
        finally:
            errlog.close()

        steps.append({"name": "shutdown", "ok": True, "detail": shutdown_detail})

    return {
        "ok": True,
        "message": f"Runtime validation passed: {len(tools)} tool(s) OK",
        "steps": steps,
    }


async def redeploy_server(name: str, mcp_manager) -> str:
    """Hot-reload a deployed custom MCP server (re-installs deps if changed)."""
    registry = _load_registry()
    if name not in registry:
        return f"Error: server '{name}' not found."

    if not registry[name].get("deployed"):
        return f"Error: server '{name}' is not deployed. Deploy it first."

    # ── Re-install dependencies if they changed ──────────────────────────
    pip_ok, pip_msg = await install_requirements(name)
    if not pip_ok:
        return (
            f"Redeploy failed: dependency installation failed for '{name}'.\n"
            f"{pip_msg}"
        )

    yaml_name = f"custom-{name}"
    if mcp_manager:
        try:
            await mcp_manager.reload_server(yaml_name)
        except Exception as e:
            return f"Redeploy failed: {e}"

    logger.info("redeploy_server: '%s' reloaded", name)
    result_msg = f"Server '{name}' redeployed: hot-reload complete."
    if pip_msg:
        result_msg += f"\n{pip_msg}"
    return result_msg


async def remove_server(name: str, mcp_manager) -> str:
    """Disconnect and unregister a custom MCP server (keeps files)."""
    registry = _load_registry()
    yaml_name = f"custom-{name}"

    # Disconnect from MCPManager
    if mcp_manager:
        await mcp_manager.uninstall_server(yaml_name)

    # Remove from mcp_servers.yaml
    remove_server_from_yaml(yaml_name)

    # Update registry
    if name in registry:
        registry[name]["deployed"] = False
        _save_registry(registry)

    return f"Server '{name}' disconnected from NEXUS. Files kept at mcp_servers/{name}/"
