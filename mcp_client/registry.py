"""MCP server registry — config persistence and lookup."""

import asyncio
import logging
from dataclasses import dataclass, field

import httpx

logger = logging.getLogger(__name__)


@dataclass
class MCPPackageInfo:
    name: str
    description: str
    registry_type: str  # "npm" | "pypi" | "remote"
    package_id: str
    version: str
    transport: str  # "stdio" | "http"
    env_vars: list[str] = field(default_factory=list)
    repo_url: str = ""
    source: str = ""  # "official" | "glama"


def _pkg(name: str, desc: str, package_id: str, env_vars: list[str] | None = None,
         repo: str = "", reg_type: str = "npm", transport: str = "stdio") -> MCPPackageInfo:
    return MCPPackageInfo(
        name=name, description=desc, registry_type=reg_type, package_id=package_id,
        version="", transport=transport, env_vars=env_vars or [], repo_url=repo, source="featured",
    )


FEATURED_CATALOG: dict[str, list[MCPPackageInfo]] = {
    "Файлы и базы данных": [
        _pkg("Filesystem", "Чтение, запись и управление файлами и директориями",
             "@modelcontextprotocol/server-filesystem",
             repo="https://github.com/modelcontextprotocol/servers"),
        _pkg("PostgreSQL", "Запросы к PostgreSQL базам данных, инспекция схемы",
             "@modelcontextprotocol/server-postgres", ["POSTGRES_CONNECTION_STRING"],
             repo="https://github.com/modelcontextprotocol/servers"),
        _pkg("SQLite", "Работа с локальными SQLite базами данных",
             "mcp-server-sqlite",
             repo="https://github.com/nicholasgriffintn/mcp-server-sqlite"),
    ],
    "Поиск и веб": [
        _pkg("Brave Search", "Веб-поиск через Brave Search API",
             "@modelcontextprotocol/server-brave-search", ["BRAVE_API_KEY"],
             repo="https://github.com/modelcontextprotocol/servers"),
        _pkg("Tavily Search", "AI-оптимизированный веб-поиск через Tavily",
             "tavily-mcp", ["TAVILY_API_KEY"],
             repo="https://github.com/tavily-ai/tavily-mcp"),
    ],
    "Разработка": [
        _pkg("GitHub", "Репозитории, issues, PR, файлы через GitHub API",
             "@modelcontextprotocol/server-github", ["GITHUB_PERSONAL_ACCESS_TOKEN"],
             repo="https://github.com/modelcontextprotocol/servers"),
        _pkg("Context7", "Актуальная документация и примеры кода любых библиотек",
             "@upstash/context7-mcp",
             repo="https://github.com/upstash/context7"),
    ],
    "Автоматизация": [
        _pkg("Puppeteer", "Управление браузером — скриншоты, клики, навигация",
             "@modelcontextprotocol/server-puppeteer",
             repo="https://github.com/modelcontextprotocol/servers"),
        _pkg("Playwright", "Автоматизация браузера через Playwright",
             "@executeautomation/playwright-mcp-server",
             repo="https://github.com/nicholasgriffintn/playwright-mcp-server"),
        _pkg("Slack", "Каналы, сообщения, реакции через Slack API",
             "@modelcontextprotocol/server-slack", ["SLACK_BOT_TOKEN", "SLACK_TEAM_ID"],
             repo="https://github.com/modelcontextprotocol/servers"),
    ],
    "Утилиты": [
        _pkg("Memory", "Персистентная память через knowledge graph",
             "@modelcontextprotocol/server-memory",
             repo="https://github.com/modelcontextprotocol/servers"),
        _pkg("Sequential Thinking", "Структурированное пошаговое рассуждение",
             "@modelcontextprotocol/server-sequential-thinking",
             repo="https://github.com/modelcontextprotocol/servers"),
        _pkg("Google Maps", "Геокодинг, маршруты, поиск мест",
             "@modelcontextprotocol/server-google-maps", ["GOOGLE_MAPS_API_KEY"],
             repo="https://github.com/modelcontextprotocol/servers"),
    ],
}


class MCPRegistryClient:
    def __init__(self):
        self._client = httpx.AsyncClient(timeout=15.0)

    def get_featured(self) -> dict[str, list[MCPPackageInfo]]:
        return FEATURED_CATALOG

    async def search(self, query: str, limit: int = 20) -> list[MCPPackageInfo]:
        official_coro = self._search_official(query, limit)
        glama_coro = self._search_glama(query, limit)
        official_results, glama_results = await asyncio.gather(
            official_coro, glama_coro, return_exceptions=True,
        )
        if isinstance(official_results, Exception):
            logger.warning(f"Official registry search error: {official_results}")
            official_results = []
        if isinstance(glama_results, Exception):
            logger.warning(f"Glama registry search error: {glama_results}")
            glama_results = []
        # Deduplicate by package_id, prefer official
        seen: dict[str, MCPPackageInfo] = {}
        for pkg in official_results:
            seen[pkg.package_id] = pkg
        for pkg in glama_results:
            if pkg.package_id not in seen:
                seen[pkg.package_id] = pkg
        return list(seen.values())[:limit]

    async def _search_official(self, query: str, limit: int) -> list[MCPPackageInfo]:
        try:
            resp = await self._client.get(
                "https://registry.modelcontextprotocol.io/v0/servers",
                params={"search": query, "limit": limit},
            )
            resp.raise_for_status()
            data = resp.json()
            entries = data.get("servers", []) if isinstance(data, dict) else []
            results = []
            for entry in entries:
                server = entry.get("server", entry) if isinstance(entry, dict) else {}
                pkgs = self._parse_official_entry(server)
                results.extend(pkgs)
            return results
        except Exception as e:
            logger.warning(f"MCP official registry search failed: {e}")
            return []

    def _parse_official_entry(self, server: dict) -> list[MCPPackageInfo]:
        """Parse one server entry from the official registry.

        A server can have multiple packages (npm, pypi, oci) and/or remotes.
        We create one MCPPackageInfo per installable package (npm/pypi only).
        If no packages but has remotes, create one for the remote.
        """
        results = []
        name = server.get("title") or server.get("name", "")
        description = server.get("description", "")
        repo = server.get("repository", {})
        repo_url = repo.get("url", "") if isinstance(repo, dict) else ""

        # Parse packages (npm/pypi — installable via npx/uvx)
        for pkg in server.get("packages", []):
            reg_type = pkg.get("registryType", "").lower()
            if reg_type not in ("npm", "pypi"):
                continue
            transport_obj = pkg.get("transport", {})
            transport = transport_obj.get("type", "stdio") if isinstance(transport_obj, dict) else "stdio"
            results.append(MCPPackageInfo(
                name=name,
                description=description,
                registry_type=reg_type,
                package_id=pkg.get("identifier", ""),
                version=pkg.get("version", server.get("version", "")),
                transport=transport,
                env_vars=[],
                repo_url=repo_url,
                source="official",
            ))

        # Parse remotes (HTTP endpoints) — only if no installable packages
        if not results:
            for remote in server.get("remotes", []):
                url = remote.get("url", "")
                if not url:
                    continue
                results.append(MCPPackageInfo(
                    name=name,
                    description=description,
                    registry_type="remote",
                    package_id=url,
                    version=server.get("version", ""),
                    transport="http",
                    env_vars=[],
                    repo_url=repo_url,
                    source="official",
                ))
                break  # Only first remote

        return results

    async def _search_glama(self, query: str, limit: int) -> list[MCPPackageInfo]:
        try:
            resp = await self._client.get(
                "https://glama.ai/api/mcp/v1/servers",
                params={"query": query, "first": limit},
            )
            resp.raise_for_status()
            data = resp.json()
            items = data.get("servers", []) if isinstance(data, dict) else []
            results = []
            for item in items:
                pkg = self._parse_glama_item(item)
                if pkg:
                    results.append(pkg)
            return results
        except Exception as e:
            logger.warning(f"MCP Glama registry search failed: {e}")
            return []

    def _parse_glama_item(self, item: dict) -> MCPPackageInfo | None:
        try:
            name = item.get("name", "")
            slug = item.get("slug", "")
            if not name and not slug:
                return None

            # Glama doesn't provide npm/pypi package IDs directly.
            # Use slug as identifier — user sees name + repo link.
            package_id = slug or item.get("id", name)

            # Extract env vars from JSON schema
            env_vars = []
            env_schema = item.get("environmentVariablesJsonSchema", {})
            if isinstance(env_schema, dict):
                env_vars = list(env_schema.get("properties", {}).keys())

            repo = item.get("repository", {})
            repo_url = repo.get("url", "") if isinstance(repo, dict) else ""

            return MCPPackageInfo(
                name=name or slug,
                description=item.get("description", ""),
                registry_type="npm",  # Glama doesn't specify; most are npm
                package_id=package_id,
                version="",
                transport="stdio",
                env_vars=env_vars,
                repo_url=repo_url,
                source="glama",
            )
        except Exception as e:
            logger.warning(f"Failed to parse Glama registry item: {e}")
            return None

    async def close(self):
        await self._client.aclose()
