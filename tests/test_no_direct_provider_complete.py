import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCAN_TARGETS = [
    ROOT / "core",
    ROOT / "memory",
    ROOT / "interfaces",
    ROOT / "cli",
    ROOT / "main.py",
]
ALLOWED_FILES = {
    ROOT / "core" / "completion_engine.py",
}


def _iter_python_files():
    for target in SCAN_TARGETS:
        if target.is_file():
            yield target
            continue
        for path in target.rglob("*.py"):
            if path in ALLOWED_FILES:
                continue
            yield path


def _attr_chain(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _attr_chain(node.value)
        return f"{parent}.{node.attr}" if parent else node.attr
    return None


def test_no_direct_provider_complete_outside_gateway():
    violations: list[str] = []

    for path in _iter_python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr != "complete":
                continue

            chain = _attr_chain(node.func.value) or "<dynamic>"
            if chain.endswith("llm_gateway") or chain.endswith("_engine") or chain == "engine":
                continue

            rel = path.relative_to(ROOT)
            violations.append(f"{rel}:{node.lineno} -> {chain}.complete(...)")

    assert not violations, "Direct .complete calls must go through llm_gateway:\n" + "\n".join(
        violations
    )
