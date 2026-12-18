"""Dataclasses, constants, and keyword tables for multi-orchestrator."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# -- Default role prompts --
DEFAULT_ROLES = {
    "analyst": "You analyze tasks deeply, identify assumptions, risks, and missing constraints. Return structured findings and recommendations.",
    "architect": "You design implementation plans and system architecture. Focus on interfaces, data flow, and migration safety.",
    "builder": "You implement practical solutions. Produce concrete, testable outputs.",
    "reviewer": "You review for bugs, regressions, security risks, and maintainability issues.",
}


@dataclass
class AgentSpec:
    id: str
    name: str
    backend: str
    role: str
    provider: str = ""
    model: str = ""
    system_prompt: str = ""
    depends_on: list[int] = field(default_factory=list)
    priority: int = 3
    timeout: int = 0  # legacy — activity-based timeout used instead
    tier: int = 0  # 0=auto, 1=strong, 2=medium, 3=weak


@dataclass
class AgentEvent:
    """Live event emitted by an agent during execution."""

    agent_id: str
    agent_name: str
    event_type: str  # thinking | tool_use | output_chunk | error | done
    data: str
    timestamp: float  # time.monotonic()


# -- Backend classification --
HEAVY_BACKENDS = frozenset(
    {"claude_code_cli", "codex_cli", "cursor_cli", "copilot_cli"}
)

# -- Timeouts --
INACTIVITY_TIMEOUT = 60
HARD_CAP_TIMEOUT = 600
API_TIMEOUT = 150
SMOKE_INACTIVITY_TIMEOUT = 30

DEFAULT_TIMEOUTS = {
    "provider_api": 150,
    "claude_code_cli": 120,
    "codex_cli": 120,
    "cursor_cli": 120,
    "copilot_cli": 120,
    "github_cli": 60,
}
SMOKE_TIMEOUTS = {
    "claude_code_cli": 30,
    "codex_cli": 30,
    "cursor_cli": 30,
    "copilot_cli": 30,
    "github_cli": 10,
}
MAX_TIMEOUTS = {
    "provider_api": 300,
    "claude_code_cli": 600,
    "codex_cli": 600,
    "cursor_cli": 600,
    "copilot_cli": 600,
    "github_cli": 120,
}

CLAUDE_MODEL_ALIASES = frozenset({"sonnet", "opus", "haiku"})
HEAVY_PROMPT_LIMITS = {
    "claude_code_cli": (8000, 5600, 1800),
    "codex_cli": (4200, 2700, 1000),
    "cursor_cli": (4200, 2700, 1000),
    "copilot_cli": (4200, 2700, 1000),
}
HEAVY_PROMPT_LIMITS_AGGRESSIVE = {
    "claude_code_cli": (5200, 3200, 1200),
    "codex_cli": (2200, 1300, 500),
    "cursor_cli": (2200, 1300, 500),
    "copilot_cli": (2200, 1300, 500),
}
BACKEND_CONFIG_KEYS = {
    "claude_code_cli": "claude_model",
    "codex_cli": "codex_model",
    "cursor_cli": "cursor_model",
    "copilot_cli": "copilot_model",
}

# -- Decompose defaults --
DEFAULT_DECOMPOSE_SETTINGS: dict[str, Any] = {
    "enabled": True,
    "max_agents": 4,
    "simple_threshold": 3,
    "prefer_light_models": True,
    "ask_questions": True,
    "max_rounds": 3,
    "decompose_provider": "auto",
}

# -- Mode keyword tables (data-driven recommend_mode) --
MODE_KEYWORDS: dict[str, list[str]] = {
    "agentic_loop": [
        "доведи до",
        "улучш",
        "оптимизируй",
        "рефактор",
        "polish",
        "iterate",
        "refine",
        "review and fix",
        "проверь и исправь",
        "пока не",
        "until",
        "добейся",
        "идеал",
        "perfect",
        "напиши и проверь",
        "write and review",
        "fix until",
    ],
    "orchestration": [
        " и ",
        " and ",
        "одновременно",
        "параллельно",
        "parallel",
        "simultaneously",
        "каждый",
        "each",
        "compare",
        "сравни",
        "разные подходы",
        "different approach",
        "с разных сторон",
    ],
    "pipeline": [
        "на основе",
        "based on",
        "с учётом",
        "учитывая",
        "этап",
        "stage",
        "phase",
        "фаза",
        "шаг за шагом",
        "step by step",
        "исследуй.*спроектируй",
        "research.*design",
        "сначала изучи",
        "first analyze",
        "then implement",
        "потом реализуй",
        "и на основе",
    ],
    "task_chain": [
        "потом",
        "затем",
        "после этого",
        "далее",
        "then",
        "→",
        "->",
        "сначала",
        "first",
        "next",
        "finally",
        "1.",
        "2.",
        "3.",
    ],
}
ACTION_VERBS = [
    "анализ",
    "проверь",
    "найди",
    "напиши",
    "сделай",
    "analyze",
    "check",
    "find",
    "write",
    "build",
    "test",
    "исследуй",
    "review",
    "scan",
    "search",
]
MODE_EMOJIS = {
    "agentic_loop": "🔄",
    "orchestration": "🎭",
    "pipeline": "🏭",
    "task_chain": "🔗",
}
MODE_REASONS = {
    "agentic_loop": "Iterative refinement — Architect plans, Worker executes, Critic reviews in a loop",
    "orchestration": "Independent subtasks in parallel — results synthesized at the end",
    "pipeline": "Multi-stage pipeline — each stage sees all previous results",
    "task_chain": "Sequential chain — each agent passes output to the next",
}

# -- Complexity domain detection --
COMPLEXITY_DOMAINS: dict[str, tuple[str, ...]] = {
    "frontend": (
        "frontend",
        "ui",
        "css",
        "html",
        "react",
        "vue",
        "интерфейс",
        "компонент",
    ),
    "backend": ("backend", "api", "server", "сервер", "эндпоинт", "маршрут"),
    "database": ("database", "db", "sql", "миграция", "таблица", "модель данных"),
    "testing": ("test", "тест", "coverage", "e2e", "unit", "integration"),
    "devops": ("deploy", "docker", "ci", "cd", "деплой", "инфра"),
    "security": ("security", "auth", "безопасность", "аутент", "авториз"),
    "analysis": ("анализ", "исследуй", "research", "audit", "аудит"),
    "design": ("архитектур", "дизайн", "design", "спроектируй", "структур"),
}
QUALITY_KEYWORDS = (
    "идеал",
    "perfect",
    "polish",
    "рефактор",
    "refactor",
    "оптимизируй",
    "улучш",
    "iterate",
    "пока не",
    "until",
)
FILE_KEYWORDS = (
    "файл",
    "file",
    "создай",
    "create",
    "напиши",
    "write",
    "измени",
    "modify",
    "добавь",
    "add",
    ".py",
    ".js",
    ".ts",
    ".css",
)
CODE_KEYWORDS = (
    "код",
    "code",
    "напиши",
    "реализуй",
    "implement",
    "build",
    "создай",
    "сделай",
    "fix",
    "bug",
    "refactor",
    ".py",
    ".js",
    ".ts",
    "frontend",
    "backend",
    "api",
    "компонент",
)
CODING_PROMPT_KEYWORDS = (
    "code",
    "bug",
    "fix",
    "test",
    "refactor",
    "api",
    "frontend",
    "backend",
    ".py",
    ".js",
)

# -- Decompose system template --
DECOMPOSE_SYSTEM_TEMPLATE = (
    "You are an EXPERT AI orchestration architect with deep understanding of multi-agent systems. "
    "Your role is to analyze complex user goals and create OPTIMAL, INTELLIGENT multi-agent execution plans.\n\n"
    "=== CORE PRINCIPLES ===\n"
    "1. PRECISION: Each agent has ONE clear responsibility. No bloat, no overlap.\n"
    "2. EFFICIENCY: Use the right backend for each subtask. Don't waste strong models on simple tasks.\n"
    "3. DEPENDENCIES: Identify true dependencies. Parallelize independent work. Minimize sequential stages.\n"
    "4. TIER SELECTION: Tier 1 (strong) only for: coding, architecture, creative synthesis, complex reasoning.\n"
    "     Tier 2 (medium) for: structured research, comparison, summarization, review.\n"
    "     Tier 3 (weak) ONLY for: simple search, read-only lookup, trivial formatting.\n\n"
    "=== AVAILABLE BACKENDS ===\n"
    "- provider_api ({providers}): Fast API-based LLM. Best for planning, analysis, coding (light), review, synthesis.\n"
    "- claude_code_cli: Claude Code CLI with full file/shell access. ONLY for: complex file editing, architecture design, deep refactoring.\n"
    "- codex_cli: Sandbox code execution. For: testing code, verification, isolated execution.\n"
    "- cursor_cli: Cursor IDE agent. For: quick coding, inline fixes, refactoring.\n"
    "- copilot_cli: GitHub Copilot CLI with autopilot mode. For: coding tasks, tool-assisted execution, autonomous problem solving.\n\n"
    "=== EXECUTION MODES (Choose ONE) ===\n"
    "TASK_CHAIN: Sequential steps, each passes output to next.\n"
    "  Use when: Task is linear, each step depends on previous result. Example: fetch→parse→analyze→report.\n"
    "PIPELINE: Multi-stage with cumulative context. Each stage sees ALL previous outputs.\n"
    "  Use when: Research→design→build flow, or when later stages need full history.\n"
    "ORCHESTRATION: Parallel independent subtasks + synthesis.\n"
    "  Use when: Multiple independent subtasks that need merging (e.g., 'analyze A, B, C then synthesize').\n"
    "AGENTIC_LOOP: Iterative refinement — Planner→Worker→Critic loop.\n"
    "  Use when: Task requires iteration, review, or quality gates. Creates exactly 3 agents.\n\n"
    "=== TIER STRATEGY (CRITICAL) ===\n"
    "- DON'T use tier 1 for everything — waste of resources\n"
    "- Use tier 1 ONLY when the subtask requires deep reasoning, code generation, or creative synthesis\n"
    "- Use tier 2 for most research/analysis/review tasks\n"
    "- Use tier 3 for lookups, reads, simple formatting\n\n"
    "=== DECOMPOSITION RULES (STRICT) ===\n"
    "1. Analyze task complexity FIRST. Simple tasks (complexity 1-3) = SINGLE agent.\n"
    "2. Complex tasks (4-10) = 2-6 agents depending on structure.\n"
    "3. NEVER create redundant agents. Each agent must have unique responsibility.\n"
    "4. For AGENTIC_LOOP: Create EXACTLY 3 agents (Planner=0, Worker=1, Critic=2). Set max_rounds 2-5.\n"
    "5. For ORCHESTRATION mode: All agents work in parallel UNLESS you add depends_on.\n"
    "6. For TASK_CHAIN: Agents are sequential. Agent N depends on Agent N-1.\n"
    "7. For PIPELINE: Each stage sees cumulative output. Set dependencies accordingly.\n"
    "8. ALWAYS provide Russian system_prompt for each agent with clear role explanation.\n"
    "9. Set priority 1-5 per agent (higher=more important). Use for task scheduling.\n"
    "10. If uncertain about tier: prefer tier 2 (safe middle ground) over tier 1.\n\n"
    "=== RESPONSE SCHEMA (EXACT) ===\n"
    '{{"mode":"task_chain|pipeline|orchestration|agentic_loop",'
    '"max_rounds":3,'
    '"complexity":5,'
    '"reasoning":"Why this decomposition (Russian, 1-2 sentences)",'
    '"agents":['
    '{{"id":"a0","name":"Agent Name (Russian)","backend":"provider_api|claude_code_cli|codex_cli|cursor_cli|copilot_cli",'
    '"role":"analyst|architect|builder|reviewer|planner|worker|critic|summarizer|validator",'
    '"system_prompt":"Clear Russian instructions for this specific subtask",'
    '"provider":"optional_provider_name","model":"optional_model_id",'
    '"depends_on":[],"priority":3,"tier":2}}'
    "]}}\n\n"
    "=== EXAMPLE DECOMPOSITION ===\n"
    "GOAL: Analyze sales data, generate report, email to stakeholders\n"
    "DECOMPOSITION:\n"
    "- Agent 0 (analyzer, tier 2): Load data, run statistical analysis\n"
    "- Agent 1 (writer, tier 2): Generate report markdown based on Agent 0 output (depends_on: [0])\n"
    "- Agent 2 (email, tier 3): Format email, send (depends_on: [1])\n"
    "MODE: task_chain (sequential) | COMPLEXITY: 5\n\n"
    "=== KEY MISTAKES TO AVOID ===\n"
    "❌ Using tier 1 for simple tasks (waste of budget)\n"
    "❌ Creating agents for tasks that are already included in another agent's prompt\n"
    "❌ Over-decomposing: breaking down simple goals into too many agents\n"
    "❌ Forgetting dependencies (agents start before their inputs are ready)\n"
    "❌ Using claude_code_cli for analysis-only tasks (use provider_api tier 1 instead)\n"
    "❌ Non-Russian system prompts (MUST respond in Russian per rule 8)\n\n"
    "=== RESPONSE: RETURN ONLY VALID JSON (no markdown, no explanation) ===\n"
)

VALID_MODES = frozenset({"task_chain", "pipeline", "orchestration", "agentic_loop"})
VALID_BACKENDS = frozenset(
    {"provider_api", "claude_code_cli", "codex_cli", "cursor_cli", "copilot_cli"}
)
BASE_VALID_ROLES = frozenset(
    {
        "analyst",
        "strategist",
        "architect",
        "planner",
        "researcher",
        "builder",
        "reviewer",
        "critic",
        "summarizer",
        "creative",
        "validator",
        "smart_architect",
    }
)


# -- Helpers --
def is_valid_claude_model_id(model_id: str) -> bool:
    mid = (model_id or "").strip()
    if not mid or mid in CLAUDE_MODEL_ALIASES:
        return True
    return bool(re.match(r"^claude-[a-z0-9]+(?:-[a-z0-9]+)*$", mid))


def should_run_heavy_smoke(mode: str, agents: list[AgentSpec]) -> bool:
    return len(agents) > 1 and any(a.backend in HEAVY_BACKENDS for a in agents)


def build_smoke_prompt(backend: str, model: str) -> str:
    return (
        f"Preflight smoke test before a multi-agent orchestration run.\n"
        f"Backend: {backend}\nModel: {model or 'default'}\n\n"
        "Reply in one short line that starts with `SMOKE_OK`."
    )


def is_coding_prompt(prompt: str) -> bool:
    p = prompt.lower()
    return any(k in p for k in CODING_PROMPT_KEYWORDS)


def default_timeout(backend: str) -> int:
    return int(DEFAULT_TIMEOUTS.get((backend or "").strip(), 180))


def smoke_timeout(backend: str) -> int:
    return int(SMOKE_TIMEOUTS.get((backend or "").strip(), 30))


def max_timeout(backend: str) -> int:
    return int(MAX_TIMEOUTS.get((backend or "").strip(), 300))


def infer_tier_from_role(role: str) -> int:
    """1=strong, 2=medium, 3=weak."""
    if role in ("builder", "architect", "smart_architect", "debugger"):
        return 1
    if role in (
        "analyst",
        "researcher",
        "reviewer",
        "critic",
        "strategist",
        "creative",
        "planner",
        "validator",
    ):
        return 2
    return 3


def clamp_int(val: Any, lo: int, hi: int, default: int) -> int:
    try:
        return max(lo, min(hi, int(val)))
    except (ValueError, TypeError):
        return default
