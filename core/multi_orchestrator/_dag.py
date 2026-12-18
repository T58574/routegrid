"""DAG helpers: topological sort, visualization metadata, serialization."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict
from typing import Any

from core.multi_orchestrator._types import AgentSpec


def topological_sort(agents: list[AgentSpec]) -> list[list[int]]:
    """Kahn's algorithm → execution layers (each layer is parallelizable)."""
    n = len(agents)
    in_deg = [0] * n
    adj: dict[int, list[int]] = defaultdict(list)
    for i, a in enumerate(agents):
        for dep in a.depends_on:
            if 0 <= dep < n and dep != i:
                adj[dep].append(i)
                in_deg[i] += 1
    layers: list[list[int]] = []
    queue = [i for i in range(n) if in_deg[i] == 0]
    visited: set[int] = set()
    while queue:
        layers.append(sorted(queue))
        nxt: list[int] = []
        for node in queue:
            visited.add(node)
            for nb in adj[node]:
                in_deg[nb] -= 1
                if in_deg[nb] == 0:
                    nxt.append(nb)
        queue = nxt
    remaining = [i for i in range(n) if i not in visited]
    if remaining:
        layers.append(remaining)
    return layers


def compute_dag_info(agents: list[AgentSpec]) -> dict[str, Any]:
    """DAG metadata for frontend visualization."""
    n = len(agents)
    edges = [
        {"from": dep, "to": i}
        for i, a in enumerate(agents)
        for dep in a.depends_on
        if 0 <= dep < n
    ]
    layers = topological_sort(agents)
    layer_map = {idx: li for li, layer in enumerate(layers) for idx in layer}
    return {
        "edges": edges,
        "layers": layers,
        "layer_map": layer_map,
        "total_layers": len(layers),
    }


def serialize_agent_specs(agents: list[AgentSpec]) -> list[dict[str, Any]]:
    """Serialize AgentSpecs for frontend state sync."""
    result = []
    for a in agents:
        d = asdict(a)
        d["depends_on"] = list(a.depends_on)
        result.append(d)
    return result
