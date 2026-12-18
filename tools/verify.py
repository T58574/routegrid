"""Verification tool — syntax check, lint, diff summary."""

import asyncio
import ast
import importlib.util
import logging
import py_compile
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)


async def verify_code(file_path: str, check_diff: bool = False) -> str:
    def _run() -> str:
        path = Path(file_path)
        if not path.exists():
            return f"Error: file not found: {file_path}"
        if path.suffix != ".py":
            return f"Error: only .py files supported, got: {path.suffix}"

        results = []

        # Phase 1: Syntax check
        try:
            py_compile.compile(str(path), doraise=True)
            results.append("PASS syntax: no syntax errors")
        except py_compile.PyCompileError as e:
            results.append(f"FAIL syntax: {e}")

        # Phase 2: Import check (AST-based — safe, no code execution)
        try:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source)
            import_names = []
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        import_names.append(alias.name.split(".")[0])
                elif isinstance(node, ast.ImportFrom):
                    if node.module:
                        import_names.append(node.module.split(".")[0])
            missing = []
            for mod_name in set(import_names):
                spec = importlib.util.find_spec(mod_name)
                if spec is None:
                    missing.append(mod_name)
            if missing:
                results.append(f"FAIL imports: unresolved modules: {', '.join(missing)}")
            else:
                results.append(f"PASS imports: all {len(set(import_names))} imports resolved")
        except SyntaxError:
            results.append("SKIP imports: syntax error prevents parsing")
        except Exception as e:
            results.append(f"WARN imports: {e}")

        # Phase 3: Ruff lint
        try:
            ruff = subprocess.run(
                ["ruff", "check", "--output-format=text", str(path)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if ruff.returncode == 0:
                results.append("PASS lint: ruff found no issues")
            else:
                issues = (ruff.stdout or ruff.stderr).strip()
                results.append(f"FAIL lint:\n{issues}")
        except FileNotFoundError:
            results.append("SKIP lint: ruff not installed")
        except subprocess.TimeoutExpired:
            results.append("SKIP lint: ruff timed out")

        # Phase 4: Type hint coverage
        try:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source)
            funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
            if not funcs:
                results.append("SKIP type_hints: no functions found")
            else:
                unannotated = []
                for fn in funcs:
                    missing = []
                    for arg in fn.args.args:
                        if arg.annotation is None and arg.arg != "self":
                            missing.append(arg.arg)
                    if fn.returns is None:
                        missing.append("return")
                    if missing:
                        unannotated.append(f"{fn.name}: missing [{', '.join(missing)}]")
                if unannotated:
                    results.append(f"WARN type_hints: {len(unannotated)}/{len(funcs)} functions incomplete:\n  " + "\n  ".join(unannotated))
                else:
                    results.append(f"PASS type_hints: all {len(funcs)} functions annotated")
        except Exception as e:
            results.append(f"WARN type_hints: {e}")

        # Phase 5: Git diff summary
        if check_diff:
            try:
                diff = subprocess.run(
                    ["git", "diff", "--stat", "HEAD", "--", str(path)],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    cwd=str(path.parent),
                )
                diff_detail = subprocess.run(
                    ["git", "diff", "HEAD", "--", str(path)],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    cwd=str(path.parent),
                )
                stat = diff.stdout.strip()
                detail = diff_detail.stdout.strip()
                if not stat and not detail:
                    # Try staged changes
                    diff = subprocess.run(
                        ["git", "diff", "--cached", "--stat", "--", str(path)],
                        capture_output=True, text=True, timeout=10, cwd=str(path.parent),
                    )
                    stat = diff.stdout.strip()
                if stat:
                    results.append(f"PASS diff:\n{stat}")
                else:
                    results.append("PASS diff: no changes vs HEAD")
            except FileNotFoundError:
                results.append("SKIP diff: git not found")
            except subprocess.TimeoutExpired:
                results.append("SKIP diff: git timed out")

        passed = sum(1 for r in results if r.startswith("PASS"))
        failed = sum(1 for r in results if r.startswith("FAIL"))
        header = f"=== verify_code: {path.name} | {passed} passed, {failed} failed ==="
        return header + "\n" + "\n".join(results)

    return await asyncio.to_thread(_run)


def get_tool_definitions() -> list[dict]:
    return [
        {
            "name": "verify_code",
            "description": (
                "Run a 5-phase quality check on a Python file: "
                "syntax (py_compile), imports (module load), lint (ruff), "
                "type hint coverage (AST), and optionally a git diff summary. "
                "Use after editing code to confirm it is valid."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "file_path": {
                        "type": "string",
                        "description": "Absolute or relative path to the .py file to verify",
                    },
                    "check_diff": {
                        "type": "boolean",
                        "description": "If true, include a git diff --stat summary of changes",
                    },
                },
                "required": ["file_path"],
            },
            "func": verify_code,
        }
    ]
