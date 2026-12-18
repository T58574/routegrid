"""MCP client manager — server lifecycle, tool discovery."""

import asyncio
import atexit
import logging
import os
import re
import threading
from dataclasses import dataclass, field
from typing import Any

import httpx
import yaml
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
try:
    from mcp.client.streamable_http import streamable_http_client
except ImportError:
    from mcp.client.streamable_http import streamablehttp_client as streamable_http_client  # type: ignore[no-redef]

logger = logging.getLogger(__name__)


class _MCPStderrWriter:
    """Captures MCP server stderr via OS pipe for diagnostics.

    MCP SDK passes errlog as stderr= to subprocess, which requires fileno().
    We create a real OS pipe: write-end goes to the subprocess,
    read-end is consumed by a background thread that logs output.
    """

    MAX_LINES = 200

    def __init__(self, server_name: str, lines: list):
        self._name = server_name
        self._lines = lines
        self._read_fd, self._write_fd = os.pipe()
        self._thread: threading.Thread | None = None

    def fileno(self) -> int:
        return self._write_fd

    def write(self, s: str) -> int:
        # Fallback if called directly (not via subprocess fd)
        self._append(s)
        return len(s)

    def flush(self) -> None:
        pass

    def start_reader(self):
        """Start background thread reading from the pipe's read end."""
        self._thread = threading.Thread(target=self._read_loop, daemon=True)
        self._thread.start()

    def _read_loop(self):
        try:
            with os.fdopen(self._read_fd, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    self._append(line)
        except OSError:
            pass

    def _append(self, s: str):
        stripped = s.rstrip("\n\r")
        if stripped:
            logger.debug(f"MCP '{self._name}' stderr: {stripped}")
            self._lines.append(stripped)
            if len(self._lines) > self.MAX_LINES:
                del self._lines[: len(self._lines) - self.MAX_LINES]

    def close(self):
        """Close write end so the reader thread exits."""
        try:
            os.close(self._write_fd)
        except OSError:
            pass


@dataclass
class MCPServerConnection:
    name: str
    config: dict
    session: ClientSession | None = None
    tools: list[str] = field(default_factory=list)
    _cm_transport: Any = None
    _cm_session: Any = None
    _http_client: Any = None
    _errlog: Any = None
    _stdio_task: asyncio.Task | None = None
    _stop_event: asyncio.Event | None = None
    _started_event: asyncio.Event | None = None
    _startup_error: Exception | None = None
    _connected: bool = False
    _stderr_lines: list = field(default_factory=list)


class MCPManager:
    MAX_TOOLS_PER_SERVER = 50
    _SERVER_NAME_RE = re.compile(r"^[a-z0-9_-]+$")

    @staticmethod
    def _default_config_path() -> str:
        from config import get_config_path
        return str(get_config_path("mcp_servers.yaml"))

    def __init__(self, tool_registry, config_path: str | None = None):
        self._registry = tool_registry
        self._config_path = config_path or self._default_config_path()
        self._servers: dict[str, MCPServerConnection] = {}
        self._reload_locks: dict[str, asyncio.Lock] = {}
        atexit.register(self._atexit_cleanup)

    async def start(self) -> dict[str, bool]:
        config = self._load_config()
        results: dict[str, bool] = {}
        for name, server_config in config.items():
            if not server_config.get("enabled", True):
                continue
            server = MCPServerConnection(name=name, config=server_config)
            self._servers[name] = server
            self._reload_locks[name] = asyncio.Lock()
            try:
                await self._connect_server(server)
                await self._register_tools(server)
                results[name] = True
            except Exception as e:
                logger.warning(f"MCP '{name}': failed to connect — {e}")
                results[name] = False
        return results

    async def stop(self):
        for server in list(self._servers.values()):
            try:
                await self._disconnect_server(server)
            except Exception as e:
                logger.error(f"MCP '{server.name}': error during stop — {e}")
        self._servers.clear()
        self._reload_locks.clear()

    async def reload_server(self, name: str) -> bool:
        if name not in self._servers:
            return False
        async with self._reload_locks[name]:
            server = self._servers[name]
            try:
                await self._disconnect_server(server)
                self._registry.unregister_mcp_group(f"mcp_{name}")
                config = self._load_config()
                new_config = config.get(name)
                if not new_config:
                    logger.warning(f"MCP '{name}': not found in config after reload")
                    return False
                server.config = new_config
                server.tools = []
                await self._connect_server(server)
                await self._register_tools(server)
                return True
            except Exception as e:
                logger.error(f"MCP '{name}': reload failed — {e}")
                return False

    async def install_server(self, name: str, config: dict) -> tuple[bool, str]:
        """Connect a new server at runtime. Returns (success, error_message)."""
        if name in self._servers:
            return False, "Server already exists"
        server = MCPServerConnection(name=name, config=config)
        self._servers[name] = server
        self._reload_locks[name] = asyncio.Lock()
        try:
            await self._connect_server(server)
            await self._register_tools(server)
            return True, ""
        except Exception as e:
            logger.error(f"MCP '{name}': install failed — {e}")
            self._servers.pop(name, None)
            self._reload_locks.pop(name, None)
            return False, self._humanize_error(e)

    async def uninstall_server(self, name: str) -> bool:
        """Disconnect and remove a server at runtime."""
        server = self._servers.get(name)
        if not server:
            return False
        try:
            await self._disconnect_server(server)
        except Exception as e:
            logger.error(f"MCP '{name}': disconnect error during uninstall — {e}")
        self._registry.unregister_mcp_group(f"mcp_{name}")
        self._servers.pop(name, None)
        self._reload_locks.pop(name, None)
        return True

    def get_installed_names(self) -> set[str]:
        """Return set of server names from loaded YAML config."""
        config = self._load_config()
        return set(config.keys())

    def get_servers_info(self) -> list[dict]:
        result = []
        for name, server in self._servers.items():
            result.append({
                "name": name,
                "transport": server.config.get("transport", "stdio"),
                "connected": server._connected,
                "tools_count": len(server.tools),
                "tools": list(server.tools),
                "enabled": server.config.get("enabled", True),
            })
        return result

    @staticmethod
    def _humanize_error(e: Exception) -> str:
        msg = str(e)
        if "Errno 9" in msg or "Bad file descriptor" in msg:
            return "Процесс сервера завершился неожиданно. Проверьте команду запуска и наличие нужного runtime (node/npx/uvx)."
        if isinstance(e, FileNotFoundError) or "No such file" in msg or "cannot find the file" in msg.lower():
            return "Команда запуска не найдена. Убедитесь что node/npx/uvx установлены и доступны в PATH."
        if isinstance(e, TimeoutError) or "timed out" in msg.lower():
            return "Сервер не ответил за 30 секунд. Возможно, зависание при инициализации."
        if "Connection refused" in msg:
            return "Сервер отклонил подключение. Проверьте URL и порт."
        return msg

    async def _connect_server(self, server: MCPServerConnection):
        transport = server.config.get("transport", "stdio")
        try:
            if transport == "stdio":
                env = self._resolve_env(server.config.get("env", {}))
                full_env = {**os.environ, **env}
                params = StdioServerParameters(
                    command=server.config["command"],
                    args=server.config.get("args", []),
                    env=full_env,
                )
                errlog = _MCPStderrWriter(server.name, server._stderr_lines)
                errlog.start_reader()
                server._errlog = errlog
                server._stop_event = asyncio.Event()
                server._started_event = asyncio.Event()
                server._startup_error = None
                server._stdio_task = asyncio.create_task(
                    self._run_stdio_lifecycle(server, params),
                    name=f"mcp-stdio-{server.name}",
                )
                await asyncio.wait_for(server._started_event.wait(), timeout=35.0)
                if server._startup_error:
                    raise server._startup_error
                if not server._connected or not server.session:
                    raise RuntimeError(f"MCP '{server.name}': stdio session failed to start")
                return

            if transport == "http":
                url = server.config["url"]
                self._validate_transport(server)
                headers = self._resolve_env(server.config.get("headers", {}))
                http_client = httpx.AsyncClient(headers=headers) if headers else None
                if http_client:
                    await http_client.__aenter__()
                    server._http_client = http_client
                transport_cm = streamable_http_client(url=url, http_client=http_client)
                read_stream, write_stream, _ = await transport_cm.__aenter__()
                server._cm_transport = transport_cm
            else:
                raise ValueError(f"Unsupported transport: {transport}")

            session_cm = ClientSession(read_stream, write_stream)
            server.session = await session_cm.__aenter__()
            server._cm_session = session_cm
            try:
                await asyncio.wait_for(server.session.initialize(), timeout=30.0)
            except asyncio.TimeoutError:
                raise TimeoutError("initialize() timed out after 30s")
            server._connected = True
        except Exception:
            if server._stdio_task:
                if server._stop_event and not server._stop_event.is_set():
                    server._stop_event.set()
                if not server._stdio_task.done():
                    server._stdio_task.cancel()
                try:
                    await server._stdio_task
                except BaseException:
                    pass
            if server._cm_session:
                try:
                    await server._cm_session.__aexit__(None, None, None)
                except Exception:
                    pass
            if server._cm_transport:
                try:
                    await server._cm_transport.__aexit__(None, None, None)
                except Exception:
                    pass
            if server._http_client:
                try:
                    await server._http_client.__aexit__(None, None, None)
                except Exception:
                    pass
            server.session = None
            server._cm_transport = None
            server._cm_session = None
            server._http_client = None
            if server._errlog:
                server._errlog.close()
                server._errlog = None
            server._stdio_task = None
            server._stop_event = None
            server._started_event = None
            server._startup_error = None
            server._connected = False
            raise

    async def _disconnect_server(self, server: MCPServerConnection):
        if server._stdio_task:
            if server._stop_event and not server._stop_event.is_set():
                server._stop_event.set()
            try:
                await asyncio.wait_for(server._stdio_task, timeout=5.0)
            except asyncio.TimeoutError:
                server._stdio_task.cancel()
                try:
                    await server._stdio_task
                except BaseException:
                    pass
                logger.error(f"MCP '{server.name}': stdio lifecycle forced cancel after timeout")
            except Exception as e:
                logger.error(f"MCP '{server.name}': stdio lifecycle exit error - {e}")
            finally:
                server._stdio_task = None
                server._stop_event = None
                server._started_event = None
                server._startup_error = None

        if server._cm_session:
            try:
                await asyncio.wait_for(server._cm_session.__aexit__(None, None, None), timeout=5.0)
            except Exception as e:
                logger.error(f"MCP '{server.name}': session exit error - {e}")
        if server._cm_transport:
            try:
                await asyncio.wait_for(server._cm_transport.__aexit__(None, None, None), timeout=5.0)
            except Exception as e:
                logger.error(f"MCP '{server.name}': transport exit error - {e}")
        if server._http_client:
            try:
                await server._http_client.__aexit__(None, None, None)
            except Exception as e:
                logger.error(f"MCP '{server.name}': http client exit error - {e}")
        server.session = None
        server._cm_transport = None
        server._cm_session = None
        server._http_client = None
        if server._errlog:
            server._errlog.close()
            server._errlog = None
        server._connected = False

    async def _run_stdio_lifecycle(self, server: MCPServerConnection, params: StdioServerParameters):
        """Own stdio context so enter/exit happen in the same asyncio task."""
        try:
            transport_cm = stdio_client(params, errlog=server._errlog)
            server._cm_transport = transport_cm
            async with transport_cm as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    server.session = session
                    try:
                        await asyncio.wait_for(session.initialize(), timeout=30.0)
                    except asyncio.TimeoutError as e:
                        raise TimeoutError("initialize() timed out after 30s") from e
                    server._connected = True
                    if server._started_event and not server._started_event.is_set():
                        server._started_event.set()
                    if server._stop_event:
                        await server._stop_event.wait()
        except Exception as e:
            if not server._startup_error:
                server._startup_error = e
            if server._started_event and not server._started_event.is_set():
                server._started_event.set()
            else:
                logger.error(f"MCP '{server.name}': stdio lifecycle error - {e}")
        finally:
            server.session = None
            server._cm_transport = None
            server._connected = False
            if server._started_event and not server._started_event.is_set():
                server._started_event.set()

    def get_server_logs(self, name: str) -> list[str]:
        """Return captured stderr lines for a server."""
        server = self._servers.get(name)
        return list(server._stderr_lines) if server else []

    async def _register_tools(self, server: MCPServerConnection):
        cmd_str = f"{server.config.get('command')} {' '.join(str(a) for a in server.config.get('args', []))}"
        try:
            result = await asyncio.wait_for(server.session.list_tools(), timeout=30.0)
        except asyncio.TimeoutError:
            logger.error(f"MCP '{server.name}': list_tools() timed out — command: {cmd_str}")
            raise TimeoutError("list_tools() timed out after 30s")
        except Exception as e:
            stderr_tail = server._stderr_lines[-15:] if server._stderr_lines else []
            logger.error(
                f"MCP '{server.name}': list_tools() failed — {e}\n"
                f"  command: {cmd_str}\n"
                f"  stderr ({len(stderr_tail)} lines):\n"
                + ("\n".join(f"    {line}" for line in stderr_tail) or "    (no output)")
            )
            raise
        mcp_tools = result.tools

        tools_filter = set(server.config.get("tools_filter", []))
        if tools_filter:
            mcp_tools = [t for t in mcp_tools if t.name in tools_filter]

        if len(mcp_tools) > self.MAX_TOOLS_PER_SERVER:
            logger.warning(
                f"MCP '{server.name}': {len(mcp_tools)} tools exceed limit {self.MAX_TOOLS_PER_SERVER}, truncating"
            )
            mcp_tools = mcp_tools[: self.MAX_TOOLS_PER_SERVER]
        elif len(mcp_tools) > 30:
            logger.warning(f"MCP '{server.name}': {len(mcp_tools)} tools is large, may affect LLM context")

        for tool in mcp_tools:
            tool_name = f"mcp_{server.name}_{re.sub(r'[^a-z0-9_]', '_', tool.name.lower())}"
            wrapper = self._make_tool_wrapper(server, tool.name)
            schema = tool.inputSchema or {"type": "object", "properties": {}}
            self._registry.register(
                name=tool_name,
                description=tool.description or "",
                parameters=schema,
                func=wrapper,
            )
            server.tools.append(tool_name)

        self._registry.register_mcp_group(f"mcp_{server.name}", server.tools, f"MCP: {server.name}")
        logger.info(f"MCP '{server.name}': registered {len(server.tools)} tools")

    def _make_tool_wrapper(self, server: MCPServerConnection, original_tool_name: str):
        async def wrapper(**kwargs) -> str:
            if not server._connected or not server.session:
                return f"[MCP:{server.name}] Error: server disconnected"
            try:
                result = await server.session.call_tool(original_tool_name, kwargs)
                parts = []
                for block in result.content:
                    if hasattr(block, "text"):
                        parts.append(block.text)
                    else:
                        parts.append(str(block))
                text = "\n".join(parts)
                return f"[MCP:{server.name}/{original_tool_name}] {text}"
            except Exception as e:
                logger.error(f"MCP tool {server.name}/{original_tool_name} failed: {e}")
                return f"[MCP:{server.name}/{original_tool_name}] Error: {e}"

        return wrapper

    def _resolve_env(self, env_dict: dict) -> dict:
        from utils.config_helpers import resolve_env_vars_in_dict
        return resolve_env_vars_in_dict(env_dict, context="mcp_servers.yaml")

    def _load_config(self) -> dict:
        if not os.path.exists(self._config_path):
            return {}
        with open(self._config_path, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f) or {}
        servers = config.get("servers", {}) or {}
        valid = {}
        for name, cfg in servers.items():
            if self._SERVER_NAME_RE.match(name):
                valid[name] = cfg
            else:
                logger.warning(f"MCP: skipping server with invalid name '{name}'")
        return valid

    def _validate_transport(self, server: MCPServerConnection):
        url = server.config.get("url", "")
        if not url.startswith("https://"):
            host = url.split("://")[-1].split("/")[0].split(":")[0]
            if host not in ("localhost", "127.0.0.1"):
                logger.warning(f"MCP '{server.name}': HTTP without TLS — data may be exposed")

    def _atexit_cleanup(self):
        for server in self._servers.values():
            if server.config.get("transport", "stdio") == "stdio" and (server._cm_transport or server._stdio_task):
                try:
                    proc = getattr(server._cm_transport, "process", None)
                    if proc and proc.returncode is None:
                        proc.kill()
                except Exception:
                    pass

