"""Git-aware file validation and auto-commit on session end."""

import asyncio
import logging
import os
import py_compile
import subprocess
from pathlib import Path

from providers.base import Message, TaskType

logger = logging.getLogger(__name__)


class Guardian:
    """Validates NEXUS self-edits and auto-commits/pushes if checks pass."""

    def __init__(self, router, project_root: Path, notifier=None, auto_push: bool = True):
        self.router = router
        self.project_root = project_root
        self.notifier = notifier
        self.auto_push = auto_push
        self._modified_files: list[str] = []
        self._llm_gateway = None

    def set_llm_gateway(self, llm_gateway) -> None:
        self._llm_gateway = llm_gateway

    def track_file(self, path: str) -> None:
        """Record a file modification. Called by FileTrackingHook."""
        p = Path(path)
        if not p.is_absolute():
            p = self.project_root / p  # match edit_file's _validate_edit_path behavior
        resolved = p.resolve()
        # Only track files within the project root (skip edits to Documents etc.)
        try:
            resolved.relative_to(self.project_root)
        except ValueError:
            return
        resolved_str = str(resolved)
        if resolved_str not in self._modified_files:
            self._modified_files.append(resolved_str)

    def has_changes(self) -> bool:
        return len(self._modified_files) > 0

    async def validate(self) -> tuple[bool, list[str]]:
        """Run syntax + ruff checks on modified Python files.
        Returns (passed, list_of_errors).
        """
        errors: list[str] = []
        py_files = [f for f in self._modified_files if f.endswith(".py")]
        if not py_files:
            return (True, [])

        # 1. Syntax check
        for path in py_files:
            try:
                py_compile.compile(path, doraise=True)
            except py_compile.PyCompileError as e:
                errors.append(f"Syntax error in {path}: {e}")

        # 2. Ruff check
        try:
            result = await asyncio.to_thread(
                subprocess.run,
                ["ruff", "check", "--no-fix"] + py_files,
                capture_output=True,
                text=True,
                timeout=30,
                cwd=str(self.project_root),
            )
            if result.returncode != 0 and result.stdout.strip():
                errors.append(f"Ruff:\n{result.stdout.strip()}")
        except (FileNotFoundError, subprocess.TimeoutExpired):
            pass  # ruff not installed or timed out — skip

        return (len(errors) == 0, errors)

    async def _generate_commit_message(self) -> str:
        """Generate commit message from git diff using a cheap model."""
        def _run_git(args: list[str]) -> str:
            r = subprocess.run(
                ["git"] + args,
                capture_output=True, text=True, cwd=str(self.project_root)
            )
            return r.stdout.strip()

        diff_stat = await asyncio.to_thread(_run_git, ["diff", "--cached", "--stat"])
        diff = await asyncio.to_thread(_run_git, ["diff", "--cached"])
        diff = diff[:3000]

        if not diff:
            return "Auto: code update by NEXUS"

        route = self.router.select_provider(TaskType.CHAT, prefer_light=True)
        if not route or self._llm_gateway is None:
            return "Auto: code update by NEXUS"

        provider, model = route
        messages = [
            Message(
                role="system",
                content=(
                    "Generate a concise git commit message (1-2 lines) in Russian for this diff. "
                    "Start with a verb. No markdown, no quotes."
                ),
            ),
            Message(role="user", content=f"Diff stat:\n{diff_stat}\n\nDiff:\n{diff}"),
        ]
        try:
            completion, _, _ = await self._llm_gateway.complete(
                messages,
                TaskType.CHAT,
                provider=provider,
                model=model,
                prefer_light=True,
                purpose="guardian_commit_message",
            )
            if completion is None:
                return "Auto: code update by NEXUS"
            msg = completion.content.strip().strip('"').strip("'")
            return msg or "Auto: code update by NEXUS"
        except Exception as e:
            logger.warning("Guardian: commit message generation failed: %s", e)
            return "Auto: code update by NEXUS"

    async def run(self) -> str:
        """Main entry: validate → stage → generate message → commit → push."""
        if not self.has_changes():
            return ""

        passed, errors = await self.validate()

        if not passed:
            report = (
                f"Guardian: validation FAILED ({len(errors)} errors), changes NOT committed:\n"
                + "\n".join(f"  - {e}" for e in errors)
            )
            if self.notifier:
                await self.notifier.send_web_only(report)
            return report

        cwd = str(self.project_root)
        rel_files = [os.path.relpath(f, cwd) for f in self._modified_files]

        def _git(args: list[str], timeout: int = 15) -> subprocess.CompletedProcess:
            return subprocess.run(args, capture_output=True, text=True, cwd=cwd, timeout=timeout)

        # Stage files first (needed for git diff --cached in commit message generation)
        r = await asyncio.to_thread(_git, ["git", "add"] + rel_files)
        if r.returncode != 0:
            return await self._report(False, f"git add failed: {r.stderr.strip()}")

        # Generate commit message from staged diff
        commit_msg = await self._generate_commit_message()

        # Commit
        r = await asyncio.to_thread(_git, ["git", "commit", "-m", commit_msg])
        if r.returncode != 0:
            return await self._report(False, f"git commit failed: {r.stderr.strip()}")

        # Push (only if auto_push enabled)
        if self.auto_push:
            r = await asyncio.to_thread(_git, ["git", "push"], 30)
            if r.returncode != 0:
                return await self._report(False, f"git push failed: {r.stderr.strip()}")

        action = "Committed and pushed" if self.auto_push else "Committed (no push)"
        return await self._report(True, f"{action}: {commit_msg}")

    async def _report(self, success: bool, details: str) -> str:
        """Format and send guardian report."""
        report = f"Guardian: {'OK' if success else 'FAILED'} — {details}"
        if self.notifier:
            await self.notifier.send_web_only(report)
        return report

    def reset(self) -> None:
        """Clear tracked files for next session."""
        self._modified_files.clear()
