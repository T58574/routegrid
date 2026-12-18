"""Error classification, persistence, analysis, and reporting."""

from __future__ import annotations

import logging
import re
from typing import Any

from core.multi_orchestrator._types import AgentSpec

logger = logging.getLogger(__name__)

# Compiled regex table for error classification
_ERROR_PATTERNS = [
    (
        "invalid_model",
        re.compile(
            r"model_not_found|invalid.?model|unknown model|unsupported model|invalid model id"
        ),
    ),
    (
        "prompt_overflow",
        re.compile(
            r"separator is not found|separator is found|chunk exceed|chunk is longer than limit|longer than limit|context length|prompt is too long|too large"
        ),
    ),
    ("timeout", re.compile(r"timed?\s*out|timeout")),
    (
        "infra_unavailable",
        re.compile(
            r"no available provider|cli not found|not found in path|connection error"
        ),
    ),
]


def is_error_meta(meta: dict[str, Any] | None) -> bool:
    return str((meta or {}).get("provider", "")).strip().lower() == "error"


def classify_error_message(message: str) -> str:
    text = (message or "").lower()
    for kind, pattern in _ERROR_PATTERNS:
        if pattern.search(text):
            return kind
    return "runtime"


def collect_provider_models(provider: Any) -> set[str]:
    models: set[str] = set()
    for attr in ("MODEL_CHAINS", "MODEL_CHAINS_LIGHT"):
        chains = getattr(provider, attr, {}) or {}
        if not isinstance(chains, dict):
            continue
        for chain in chains.values():
            if isinstance(chain, list):
                models.update(m for raw in chain if (m := str(raw or "").strip()))
    return models


def build_failure_entry(
    agent: AgentSpec, meta: dict[str, Any], output: str
) -> dict[str, str]:
    raw = str(meta.get("error_message", "") or "").strip() or str(output or "").strip()
    if raw.startswith("[ERROR:") and raw.endswith("]"):
        raw = raw[7:-1].strip()
    return {
        "agent": agent.name,
        "backend": agent.backend,
        "kind": str(meta.get("error_kind", "") or "").strip() or "runtime",
        "message": raw or "unknown failure",
    }


def build_failure_report(goal: str, failures: list[dict[str, str]]) -> str:
    lines = [
        "Run failed: no agent produced a successful output.",
        "",
        "Goal:",
        goal.strip() or "(empty goal)",
        "",
        "Observed failures:",
    ]
    if failures:
        for idx, f in enumerate(failures[:12], 1):
            lines.append(
                f"{idx}. {f.get('agent', 'Agent')} [{f.get('backend', 'unknown')}] {f.get('kind', 'runtime')}: {f.get('message', 'unknown failure')}"
            )
        if len(failures) > 12:
            lines.append(f"... and {len(failures) - 12} more failures.")
    else:
        lines.append("1. No detailed failure payload was captured.")
    lines.extend(
        [
            "",
            "Immediate recovery actions:",
            "1. Validate model IDs for each backend before full orchestration run.",
            "2. Run a 1-agent smoke task (same backend/model) before running a large graph.",
            "3. Lower per-agent timeout or split heavy tasks into smaller stages.",
        ]
    )
    return "\n".join(lines).strip()


def build_codex_emergency_prompt(prompt: str) -> str:
    text = (prompt or "").strip()
    if not text:
        return "Goal:\nProvide a concise actionable answer."
    head = text[:900].strip()
    tail = text[-300:].strip() if len(text) > 1200 else ""
    parts = [
        "Prompt was emergency-compacted after repeated Codex chunk overflow.",
        "Keep output concise and actionable.",
        "",
        head,
    ]
    if tail:
        parts.extend(["", "[... context omitted due backend limits ...]", "", tail])
    return "\n".join(parts).strip()


async def save_error(run_id: str, failure: dict[str, str], model: str = "") -> None:
    try:
        from memory.db import get_connection

        db = await get_connection()
        try:
            await db.execute(
                "INSERT INTO orchestrator_errors (run_id, agent_name, backend, model, error_kind, error_message) VALUES (?, ?, ?, ?, ?, ?)",
                (
                    run_id,
                    failure.get("agent", ""),
                    failure.get("backend", ""),
                    model,
                    failure.get("kind", "runtime"),
                    failure.get("message", ""),
                ),
            )
            await db.commit()
        finally:
            await db.close()
    except Exception as e:
        logger.warning("save_error: %s", e)


async def analyze_errors(
    run_id: str, failures: list[dict[str, str]], router: Any, llm_gateway: Any | None
) -> None:
    if not failures:
        return
    try:
        from providers.base import Message, TaskType

        route = router.select_provider(
            TaskType.CHAT, prefer_light=True, needs_tools=False
        )
        if not route or llm_gateway is None:
            return
        provider, model = route
        errors_text = "\n".join(
            f"- {f.get('agent')} [{f.get('backend')}] {f.get('kind')}: {f.get('message')}"
            for f in failures[:10]
        )
        result, _, _ = await llm_gateway.complete(
            [
                Message(
                    role="user",
                    content=f"Analyze these orchestration errors and suggest fixes in 2-3 sentences:\n{errors_text}",
                )
            ],
            TaskType.CHAT,
            provider=provider,
            model=model,
            prefer_light=True,
            purpose="multi_orchestrator_error_analysis",
            run_id=run_id,
        )
        if result is None:
            return
        analysis = (result.content or "").strip()
        if not analysis:
            return
        from memory.db import get_connection

        db = await get_connection()
        try:
            await db.execute(
                "UPDATE orchestrator_errors SET llm_analysis = ? WHERE run_id = ?",
                (analysis, run_id),
            )
            await db.commit()
        finally:
            await db.close()
    except Exception as e:
        logger.warning("analyze_errors: %s", e)
