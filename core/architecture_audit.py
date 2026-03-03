import ast
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable


ARCH_MODULE_DIRS: dict[str, tuple[str, tuple[str, ...]]] = {
    "core": ("core", (".py",)),
    "providers": ("providers", (".py",)),
    "tools": ("tools", (".py",)),
    "audio": ("audio", (".py",)),
    "memory": ("memory", (".py",)),
    "interfaces": ("interfaces", (".py",)),
    "symbiont": ("symbiont", (".py",)),
    "scheduler": ("scheduler", (".py",)),
    "mcp_client": ("mcp_client", (".py",)),
    "web": ("web", (".js", ".css", ".html")),
    "cli": ("cli", (".py",)),
    "data": ("data", (".yaml", ".json")),
    "utils": ("utils", (".py",)),
}


@dataclass
class _Issue:
    severity: str
    title: str
    reason: str

    def to_dict(self) -> dict:
        return {
            "severity": self.severity,
            "title": self.title,
            "reason": self.reason,
        }


def _iter_files(base_dir: Path, extensions: tuple[str, ...]) -> Iterable[Path]:
    if not base_dir.is_dir():
        return []
    out: list[Path] = []
    for root, _, files in os.walk(base_dir):
        root_path = Path(root)
        for file_name in files:
            if file_name.endswith(extensions):
                out.append(root_path / file_name)
    return out


def _count_nonempty_loc(path: Path) -> int:
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as fh:
            return sum(1 for line in fh if line.strip())
    except OSError:
        return 0


def _path_to_module_name(project_root: Path, path: Path) -> str | None:
    if path.suffix != ".py":
        return None
    try:
        rel = path.relative_to(project_root).as_posix()
    except ValueError:
        return None
    if rel.endswith("/__init__.py"):
        rel = rel[: -len("/__init__.py")]
    elif rel.endswith(".py"):
        rel = rel[:-3]
    return rel.replace("/", ".")


def _safe_parse(path: Path) -> ast.AST | None:
    try:
        source = path.read_text(encoding="utf-8", errors="ignore")
        return ast.parse(source)
    except (OSError, SyntaxError, UnicodeDecodeError):
        return None


def _collect_imports(tree: ast.AST, module_name: str) -> set[str]:
    imports: set[str] = set()
    module_parts = module_name.split(".")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if not node.module:
                continue
            if node.level > 0:
                parent_parts = module_parts[: max(0, len(module_parts) - node.level)]
                if parent_parts:
                    imports.add(".".join(parent_parts + [node.module]))
                else:
                    imports.add(node.module)
            else:
                imports.add(node.module)
    return imports


def _score_and_issues(metrics: dict) -> tuple[int, str, list[dict], list[str]]:
    score = 100
    issues: list[_Issue] = []
    candidates: list[str] = []
    loc = metrics.get("loc", 0)
    max_file_loc = metrics.get("max_file_loc", 0)
    max_function_loc = metrics.get("max_function_loc", 0)
    avg_function_loc = metrics.get("avg_function_loc", 0)
    outbound = metrics.get("outbound_deps", 0)

    if loc > 3000:
        score -= 25
        issues.append(
            _Issue(
                "high",
                "Very large module",
                f"Module size is {loc} LOC. Split by bounded context and isolate adapters.",
            )
        )
        candidates.append("Split module into vertical slices with explicit public API.")
    elif loc > 1800:
        score -= 15
        issues.append(
            _Issue(
                "medium",
                "Large module",
                f"Module size is {loc} LOC. Plan gradual decomposition.",
            )
        )
        candidates.append("Extract services/helpers to reduce context size per file.")

    if max_file_loc > 900:
        score -= 20
        issues.append(
            _Issue(
                "high",
                "God file detected",
                f"Largest file has {max_file_loc} LOC.",
            )
        )
        candidates.append("Split top file by endpoint or use-case groups.")
    elif max_file_loc > 500:
        score -= 10
        issues.append(
            _Issue(
                "medium",
                "Heavy file detected",
                f"Largest file has {max_file_loc} LOC.",
            )
        )
        candidates.append("Move cohesive chunks into dedicated modules.")

    if max_function_loc > 220:
        score -= 20
        issues.append(
            _Issue(
                "high",
                "Very long function",
                f"Longest function is {max_function_loc} LOC.",
            )
        )
        candidates.append("Break long functions into pipeline stages with typed inputs.")
    elif max_function_loc > 120:
        score -= 10
        issues.append(
            _Issue(
                "medium",
                "Long function",
                f"Longest function is {max_function_loc} LOC.",
            )
        )
        candidates.append("Extract control flow branches into helper functions.")

    if avg_function_loc > 45:
        score -= 10
        issues.append(
            _Issue(
                "medium",
                "High average function size",
                f"Average function is {avg_function_loc} LOC.",
            )
        )

    if outbound > 6:
        score -= 15
        issues.append(
            _Issue(
                "medium",
                "High dependency fan-out",
                f"Module depends on {outbound} internal modules.",
            )
        )
        candidates.append("Introduce facade boundaries to reduce direct dependencies.")

    score = max(0, min(100, score))
    if score >= 75:
        status = "healthy"
    elif score >= 50:
        status = "needs_work"
    else:
        status = "planned"

    # Keep unique suggestions and cap payload size.
    deduped_candidates = []
    for c in candidates:
        if c not in deduped_candidates:
            deduped_candidates.append(c)

    return score, status, [i.to_dict() for i in issues], deduped_candidates[:4]


def build_architecture_audit(
    project_root: str | Path,
    module_dirs: dict[str, tuple[str, tuple[str, ...]]] | None = None,
) -> dict:
    root = Path(project_root).resolve()
    module_config = module_dirs or ARCH_MODULE_DIRS
    module_ids = list(module_config.keys())

    module_file_lists: dict[str, list[Path]] = {}
    module_metrics: dict[str, dict] = {}
    all_python_files: list[Path] = []

    for module_id, (subdir, extensions) in module_config.items():
        base = root / subdir
        files = list(_iter_files(base, extensions))
        module_file_lists[module_id] = files

        loc = 0
        class_count = 0
        function_lengths: list[int] = []
        max_file_loc = 0

        for path in files:
            file_loc = _count_nonempty_loc(path)
            loc += file_loc
            if file_loc > max_file_loc:
                max_file_loc = file_loc
            if path.suffix == ".py":
                all_python_files.append(path)
                tree = _safe_parse(path)
                if not tree:
                    continue
                for node in ast.walk(tree):
                    if isinstance(node, ast.ClassDef):
                        class_count += 1
                    elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        end_lineno = getattr(node, "end_lineno", node.lineno)
                        function_lengths.append(max(1, end_lineno - node.lineno + 1))

        function_count = len(function_lengths)
        max_function_loc = max(function_lengths) if function_lengths else 0
        avg_function_loc = (
            round(sum(function_lengths) / function_count, 1) if function_lengths else 0
        )

        module_metrics[module_id] = {
            "loc": loc,
            "files": len(files),
            "classes": class_count,
            "functions": function_count,
            "max_function_loc": max_function_loc,
            "avg_function_loc": avg_function_loc,
            "max_file_loc": max_file_loc,
            "inbound_deps": 0,
            "outbound_deps": 0,
            "issues": [],
            "optimization_candidates": [],
            "health_score": 100,
            "status": "healthy",
        }

    module_name_to_group: dict[str, str] = {}
    python_files_by_module_name: dict[str, Path] = {}
    file_to_group: dict[Path, str] = {}

    for module_id, files in module_file_lists.items():
        for path in files:
            if path.suffix != ".py":
                continue
            module_name = _path_to_module_name(root, path)
            if not module_name:
                continue
            python_files_by_module_name[module_name] = path
            module_name_to_group[module_name] = module_id
            file_to_group[path] = module_id

    dep_edges: dict[tuple[str, str], int] = {}
    outbound_map: dict[str, set[str]] = {mid: set() for mid in module_ids}
    inbound_map: dict[str, set[str]] = {mid: set() for mid in module_ids}

    sorted_known_modules = sorted(module_name_to_group.keys(), key=len, reverse=True)
    for path in all_python_files:
        src_group = file_to_group.get(path)
        if not src_group:
            continue
        src_module_name = _path_to_module_name(root, path)
        if not src_module_name:
            continue
        tree = _safe_parse(path)
        if not tree:
            continue
        imports = _collect_imports(tree, src_module_name)
        for imported in imports:
            target_module_name = None
            for known in sorted_known_modules:
                if imported == known or imported.startswith(known + "."):
                    target_module_name = known
                    break
            if not target_module_name:
                continue
            target_group = module_name_to_group.get(target_module_name)
            if not target_group or target_group == src_group:
                continue
            dep_edges[(src_group, target_group)] = dep_edges.get(
                (src_group, target_group), 0
            ) + 1
            outbound_map[src_group].add(target_group)
            inbound_map[target_group].add(src_group)

    for module_id in module_ids:
        module_metrics[module_id]["outbound_deps"] = len(outbound_map[module_id])
        module_metrics[module_id]["inbound_deps"] = len(inbound_map[module_id])
        score, status, issues, candidates = _score_and_issues(module_metrics[module_id])
        module_metrics[module_id]["health_score"] = score
        module_metrics[module_id]["status"] = status
        module_metrics[module_id]["issues"] = issues
        module_metrics[module_id]["optimization_candidates"] = candidates

    edges = [
        {
            "source": source,
            "target": target,
            "label": f"imports ({weight})",
            "weight": weight,
        }
        for (source, target), weight in sorted(
            dep_edges.items(), key=lambda item: item[1], reverse=True
        )
    ]

    hotspot_modules = sorted(
        (
            {
                "module": module_id,
                "loc": m["loc"],
                "health_score": m["health_score"],
                "max_file_loc": m["max_file_loc"],
                "max_function_loc": m["max_function_loc"],
                "issues_count": len(m["issues"]),
            }
            for module_id, m in module_metrics.items()
        ),
        key=lambda x: (-x["loc"], x["health_score"]),
    )[:8]

    hotspot_files = []
    for module_id, files in module_file_lists.items():
        for path in files:
            hotspot_files.append(
                {
                    "module": module_id,
                    "file": path.relative_to(root).as_posix(),
                    "loc": _count_nonempty_loc(path),
                }
            )
    hotspot_files.sort(key=lambda x: x["loc"], reverse=True)

    hotspot_functions = []
    for path in all_python_files:
        tree = _safe_parse(path)
        if not tree:
            continue
        rel = path.relative_to(root).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                end_lineno = getattr(node, "end_lineno", node.lineno)
                length = max(1, end_lineno - node.lineno + 1)
                hotspot_functions.append(
                    {
                        "file": rel,
                        "name": node.name,
                        "line": node.lineno,
                        "loc": length,
                    }
                )
    hotspot_functions.sort(key=lambda x: x["loc"], reverse=True)

    recommendations = []
    for module_id, metrics in module_metrics.items():
        if metrics["status"] == "healthy":
            continue
        severity = "high" if metrics["health_score"] < 50 else "medium"
        recommendations.append(
            {
                "module": module_id,
                "priority": severity,
                "title": f"Refactor {module_id} boundary",
                "reason": ", ".join(issue["title"] for issue in metrics["issues"][:3])
                or "Quality metrics below threshold",
                "effort": "medium" if metrics["loc"] < 2500 else "high",
                "expected_impact": "reduce token/context overhead and improve maintainability",
            }
        )

    recommendations.sort(key=lambda x: (x["priority"] != "high", x["module"]))

    total_loc = sum(m["loc"] for m in module_metrics.values())
    healthy_count = sum(1 for m in module_metrics.values() if m["status"] == "healthy")
    modules_count = len(module_metrics)
    architecture_score = (
        round(sum(m["health_score"] for m in module_metrics.values()) / modules_count, 1)
        if modules_count
        else 100
    )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "totals": {
            "modules": modules_count,
            "loc": total_loc,
            "healthy_modules": healthy_count,
            "architecture_score": architecture_score,
        },
        "modules": module_metrics,
        "edges": edges,
        "hotspots": {
            "modules": hotspot_modules,
            "files": hotspot_files[:15],
            "functions": hotspot_functions[:20],
        },
        "recommendations": recommendations[:20],
    }
