"""Mode recommendation and complexity estimation (standalone functions)."""

from __future__ import annotations

import re
from typing import Any

from core.multi_orchestrator._types import (
    ACTION_VERBS,
    CODE_KEYWORDS,
    COMPLEXITY_DOMAINS,
    FILE_KEYWORDS,
    MODE_EMOJIS,
    MODE_KEYWORDS,
    MODE_REASONS,
    QUALITY_KEYWORDS,
)


def recommend_mode(goal: str) -> dict[str, str]:
    """Recommend best orchestration mode for a goal. Returns {mode, reason, emoji}."""
    text = goal.lower().strip()
    if not text:
        return {
            "mode": "task_chain",
            "reason": "Default for empty goals",
            "emoji": "🔗",
        }
    # Check modes in priority order
    for mode in ("agentic_loop", "pipeline", "task_chain"):
        if mode == "orchestration":
            continue  # orchestration requires verb count check, handled below
        if any(k in text for k in MODE_KEYWORDS[mode]):
            if mode == "pipeline" or mode == "task_chain" or mode == "agentic_loop":
                return {
                    "mode": mode,
                    "reason": MODE_REASONS[mode],
                    "emoji": MODE_EMOJIS[mode],
                }
    # Orchestration: conjunction + multiple action verbs
    conj_found = any(k in text for k in MODE_KEYWORDS["orchestration"])
    verb_count = sum(1 for v in ACTION_VERBS if v in text)
    if conj_found and verb_count >= 2:
        return {
            "mode": "orchestration",
            "reason": MODE_REASONS["orchestration"],
            "emoji": MODE_EMOJIS["orchestration"],
        }
    # Pipeline check
    if any(k in text for k in MODE_KEYWORDS["pipeline"]):
        return {
            "mode": "pipeline",
            "reason": MODE_REASONS["pipeline"],
            "emoji": MODE_EMOJIS["pipeline"],
        }
    # Task chain check
    if any(k in text for k in MODE_KEYWORDS["task_chain"]):
        return {
            "mode": "task_chain",
            "reason": MODE_REASONS["task_chain"],
            "emoji": MODE_EMOJIS["task_chain"],
        }
    # Fallback
    if len(text.split()) > 30 or verb_count >= 2:
        return {
            "mode": "orchestration",
            "reason": "Complex task — parallel agents with synthesis",
            "emoji": "🎭",
        }
    return {
        "mode": "task_chain",
        "reason": "Simple sequential execution",
        "emoji": "🔗",
    }


def estimate_complexity(goal: str) -> dict[str, Any]:
    """Estimate task complexity 1-10 from text analysis."""
    text = goal.lower()
    score = 1
    factors: list[str] = []
    word_count = len(text.split())
    if word_count > 100:
        score += 2
        factors.append(f"длинное описание ({word_count} слов)")
    elif word_count > 40:
        score += 1
        factors.append(f"среднее описание ({word_count} слов)")
    # Multi-domain detection (single loop)
    active_domains = [
        d for d, kw in COMPLEXITY_DOMAINS.items() if any(k in text for k in kw)
    ]
    if len(active_domains) > 2:
        score += 2
        factors.append(f"мульти-домен: {', '.join(active_domains)}")
    elif len(active_domains) > 1:
        score += 1
        factors.append(f"два домена: {', '.join(active_domains)}")
    if any(k in text for k in QUALITY_KEYWORDS):
        score += 1
        factors.append("итеративное улучшение")
    if any(k in text for k in FILE_KEYWORDS):
        score += 1
        factors.append("модификация файлов")
    task_matches = re.findall(r"\d\.\s", goal)
    if task_matches:
        score += min(len(task_matches), 3)
        factors.append(f"{len(task_matches)} явных подзадач")
    score = max(1, min(10, score))
    return {
        "score": score,
        "factors": factors,
        "domains": active_domains,
        "suggested_agents": max(2, min(6, score // 2 + 1)),
    }


def has_code_keywords(text: str) -> bool:
    return any(k in text for k in CODE_KEYWORDS)
