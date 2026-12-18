"""
GitHub CLI bridge for non-interactive calls from NEXUS.

Enhanced with:
  --json + --jq         — structured output with built-in filtering
  --paginate --slurp    — auto-pagination for large result sets
  --cache               — response caching for API calls
  GraphQL support       — complex queries via gh api graphql
  Environment setup     — GH_PROMPT_DISABLED, NO_COLOR, etc.

Requires: `gh` CLI installed and `gh auth login` (OAuth or token).
"""

from __future__ import annotations

import json
import logging
from typing import Any, AsyncGenerator

from core.cli_base import BaseCliBridge

logger = logging.getLogger(__name__)

# Default env for non-interactive automation
_GITHUB_DEFAULT_ENV = {
    "GH_PROMPT_DISABLED": "1",
    "NO_COLOR": "1",
    "GH_PAGER": "cat",
    "GH_NO_UPDATE_NOTIFIER": "1",
}


class GitHubCliBridge(BaseCliBridge):
    """Enhanced async wrapper around GitHub CLI `gh`.

    Provides structured JSON output, JQ filtering, GraphQL support,
    pagination, and caching for all GitHub operations.
    """

    _cli_name = "gh"

    def __init__(
        self,
        working_dir: str = "",
        *,
        cache_ttl_s: int = 3600,
        auto_paginate: bool = True,
        env_overrides: dict[str, str] | None = None,
    ):
        # Merge default automation env with user overrides
        merged_env = dict(_GITHUB_DEFAULT_ENV)
        if env_overrides:
            merged_env.update(env_overrides)
        super().__init__(cli_name="gh", working_dir=working_dir, env_overrides=merged_env)

        self._cache_ttl_s = max(0, int(cache_ttl_s))
        self._auto_paginate = bool(auto_paginate)

    async def test_connection(self) -> dict:
        """Test gh CLI availability and authentication status."""
        return await super().test_connection("auth", "status")

    # ── Structured Search ───────────────────────────────────────────

    async def search_repos(
        self,
        query: str,
        limit: int = 10,
        *,
        language: str = "",
        sort: str = "",
        fields: list[str] | None = None,
        jq_filter: str = "",
    ) -> dict:
        """Search for repositories with JSON output and optional JQ filtering."""
        if not self.is_available:
            return {"ok": False, "error": "gh CLI not found in PATH"}

        try:
            default_fields = ["name", "description", "url", "primaryLanguage", "stargazerCount"]
            json_fields = fields or default_fields

            args = ["search", "repos", query, "--limit", str(limit)]
            if language:
                args.extend([f"--language={language}"])
            if sort:
                args.extend([f"--sort={sort}"])
            args.extend(["--json", ",".join(json_fields)])

            if jq_filter:
                args.extend(["--jq", jq_filter])

            code, text = await self._run_capture(args, timeout_s=20.0)
            if code != 0:
                return {"ok": False, "error": text or f"exit code {code}"}

            try:
                repos = json.loads(text)
                return {"ok": True, "repos": repos if isinstance(repos, list) else []}
            except Exception:
                return {"ok": True, "result": text}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def search_issues(
        self,
        query: str,
        repo: str = "",
        state: str = "open",
        limit: int = 10,
        *,
        labels: list[str] | None = None,
        include_prs: bool = False,
        fields: list[str] | None = None,
        jq_filter: str = "",
    ) -> dict:
        """Search issues with enhanced filtering and JQ support."""
        if not self.is_available:
            return {"ok": False, "error": "gh CLI not found in PATH"}

        try:
            default_fields = ["number", "title", "state", "url", "author", "labels", "createdAt"]
            json_fields = fields or default_fields

            args = ["search", "issues", query]
            if repo:
                args.extend([f"--repo={repo}"])
            if state:
                args.extend(["--state", state])
            if labels:
                args.extend([f"--label={','.join(labels)}"])
            if include_prs:
                args.append("--include-prs")
            args.extend(["--limit", str(limit)])
            args.extend(["--json", ",".join(json_fields)])

            if jq_filter:
                args.extend(["--jq", jq_filter])

            code, text = await self._run_capture(args, timeout_s=20.0)
            if code != 0:
                return {"ok": False, "error": text or f"exit code {code}"}

            try:
                issues = json.loads(text)
                return {"ok": True, "issues": issues if isinstance(issues, list) else []}
            except Exception:
                return {"ok": True, "result": text}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def search_code(
        self,
        query: str,
        repo: str = "",
        language: str = "",
        limit: int = 10,
    ) -> dict:
        """Search code within repositories."""
        if not self.is_available:
            return {"ok": False, "error": "gh CLI not found in PATH"}

        try:
            args = ["search", "code", query]
            if repo:
                args.extend([f"--repo={repo}"])
            if language:
                args.extend([f"--language={language}"])
            args.extend(["--limit", str(limit)])
            args.extend(["--json", "path,repository,textMatches"])

            code, text = await self._run_capture(args, timeout_s=20.0)
            if code != 0:
                return {"ok": False, "error": text or f"exit code {code}"}

            try:
                results = json.loads(text)
                return {"ok": True, "results": results if isinstance(results, list) else []}
            except Exception:
                return {"ok": True, "result": text}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ── API Access ──────────────────────────────────────────────────

    async def api_call(
        self,
        endpoint: str,
        *,
        method: str = "GET",
        fields: dict[str, str] | None = None,
        typed_fields: dict[str, Any] | None = None,
        jq_filter: str = "",
        paginate: bool = False,
        cache: bool = False,
        input_file: str = "",
        silent: bool = False,
    ) -> dict:
        """Make an arbitrary GitHub API call via `gh api`.

        Args:
            endpoint: API path (e.g. 'repos/{owner}/{repo}/issues')
            method: HTTP method (GET, POST, PATCH, DELETE)
            fields: string fields (-f key=value)
            typed_fields: typed fields (-F key=value, auto-converts types)
            jq_filter: JQ expression for filtering response
            paginate: auto-paginate results
            cache: use response caching
            input_file: path to file for request body
            silent: suppress response body
        """
        if not self.is_available:
            return {"ok": False, "error": "gh CLI not found in PATH"}

        try:
            args = ["api", endpoint]

            if method != "GET":
                args.extend(["-X", method])

            # String fields (-f)
            if fields:
                for key, value in fields.items():
                    args.extend(["-f", f"{key}={value}"])

            # Typed fields (-F) — auto-converts booleans, numbers, null
            if typed_fields:
                for key, value in typed_fields.items():
                    args.extend(["-F", f"{key}={json.dumps(value) if not isinstance(value, str) else value}"])

            # JQ filter
            if jq_filter:
                args.extend(["--jq", jq_filter])

            # Pagination
            if paginate or (self._auto_paginate and method == "GET"):
                args.append("--paginate")
                if not jq_filter:
                    args.append("--slurp")

            # Caching
            if cache and self._cache_ttl_s > 0:
                args.extend(["--cache", f"{self._cache_ttl_s}s"])

            # Input file for request body
            if input_file:
                args.extend(["--input", input_file])

            # Silent mode
            if silent:
                args.append("--silent")

            code, text = await self._run_capture(args, timeout_s=30.0)
            if code != 0:
                return {"ok": False, "error": text or f"exit code {code}"}

            # Try to parse as JSON
            try:
                data = json.loads(text)
                return {"ok": True, "data": data}
            except Exception:
                return {"ok": True, "result": text}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def graphql(
        self,
        query: str,
        variables: dict[str, Any] | None = None,
        jq_filter: str = "",
        paginate: bool = False,
    ) -> dict:
        """Execute a GraphQL query via `gh api graphql`.

        Args:
            query: GraphQL query string
            variables: query variables (passed as -F key=value)
            jq_filter: JQ filter for response
            paginate: auto-paginate (query must include endCursor)
        """
        if not self.is_available:
            return {"ok": False, "error": "gh CLI not found in PATH"}

        try:
            args = ["api", "graphql", "-f", f"query={query}"]

            if variables:
                for key, value in variables.items():
                    if isinstance(value, str):
                        args.extend(["-f", f"{key}={value}"])
                    else:
                        args.extend(["-F", f"{key}={json.dumps(value)}"])

            if jq_filter:
                args.extend(["--jq", jq_filter])

            if paginate:
                args.append("--paginate")

            code, text = await self._run_capture(args, timeout_s=30.0)
            if code != 0:
                return {"ok": False, "error": text or f"exit code {code}"}

            try:
                data = json.loads(text)
                return {"ok": True, "data": data}
            except Exception:
                return {"ok": True, "result": text}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ── Repository Operations ───────────────────────────────────────

    async def get_repo_file(self, owner: str, repo: str, path: str) -> dict:
        """Fetch file contents from a GitHub repository."""
        return await self.api_call(
            f"repos/{owner}/{repo}/contents/{path}",
            cache=True,
        )

    async def get_repo_tree(self, owner: str, repo: str, ref: str = "HEAD") -> dict:
        """Get full file tree of a repository."""
        return await self.api_call(
            f"repos/{owner}/{repo}/git/trees/{ref}",
            typed_fields={"recursive": "1"},
            jq_filter=".tree[].path",
            cache=True,
        )

    async def list_workflows(self, owner: str, repo: str, limit: int = 10) -> dict:
        """List GitHub Actions workflows in a repository."""
        return await self.api_call(
            f"repos/{owner}/{repo}/actions/workflows",
            jq_filter=".workflows[] | {id, name, path, state}",
            cache=True,
        )

    async def get_pr_details(
        self,
        repo: str,
        pr_number: int,
        fields: list[str] | None = None,
    ) -> dict:
        """Get detailed PR information."""
        if not self.is_available:
            return {"ok": False, "error": "gh CLI not found in PATH"}

        default_fields = ["number", "title", "body", "state", "author", "files", "reviews", "labels"]
        json_fields = fields or default_fields

        try:
            args = ["pr", "view", str(pr_number), "-R", repo]
            args.extend(["--json", ",".join(json_fields)])

            code, text = await self._run_capture(args, timeout_s=15.0)
            if code != 0:
                return {"ok": False, "error": text or f"exit code {code}"}

            try:
                data = json.loads(text)
                return {"ok": True, "pr": data}
            except Exception:
                return {"ok": True, "result": text}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def get_rate_limit(self) -> dict:
        """Check current GitHub API rate limit status."""
        return await self.api_call(
            "rate_limit",
            jq_filter=".rate | {remaining, limit, reset}",
        )

    # ── Stream Response ─────────────────────────────────────────────

    async def stream_response(self, message: str) -> AsyncGenerator[dict, None]:
        """
        Yield websocket-friendly events for direct gh command execution.
        - {"type":"chunk","data":"..."}
        - {"type":"error","message":"..."}
        - {"type":"done", ...}
        """
        if not self.is_available:
            yield {"type": "error", "message": "GitHub CLI (gh) not found in PATH"}
            return

        try:
            # Parse message to determine which gh command to run
            cmd_parts = message.strip().split()
            if not cmd_parts:
                yield {"type": "error", "message": "Empty command"}
                return

            # Allow both 'gh search repos' and 'search repos' formats
            if cmd_parts[0].lower() == "gh":
                cmd_parts = cmd_parts[1:]

            code, text = await self._run_capture(cmd_parts, timeout_s=30.0)

            if text:
                yield {"type": "chunk", "data": text}

            if code != 0:
                yield {
                    "type": "error",
                    "message": text or f"gh exited with code {code}",
                }
                return

            yield {
                "type": "done",
                "provider": "github-cli",
                "model": "gh",
                "total_tokens": 0,
                "input_tokens": 0,
                "output_tokens": 0,
                "context_pct": 0,
            }
        except Exception as e:
            logger.error("GitHubCliBridge stream failed: %s", e, exc_info=True)
            yield {"type": "error", "message": f"GitHub CLI error: {e}"}
