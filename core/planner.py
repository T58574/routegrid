"""Task complexity analysis and ReAct planning for multi-step reasoning."""

import json
import logging
import re
from dataclasses import dataclass, field

from providers.base import TaskType, Message, CompletionResult

logger = logging.getLogger(__name__)

# High-tier model for task decomposition
DECOMPOSITION_MODEL = "DeepSeek-R1-0528"  # Tier 1, intelligence score: 92


@dataclass
class PlanStep:
    id: int
    description: str
    status: str = "pending"  # pending, in_progress, completed, failed
    result: str = ""
    tools_hint: list[str] = field(default_factory=list)
    complexity: str = "medium"  # heavy, medium, light


@dataclass
class AgentPlan:
    task: str
    steps: list[PlanStep] = field(default_factory=list)
    status: str = "executing"  # executing, completed, failed
    current_step_idx: int = 0

    @property
    def current_step(self) -> PlanStep | None:
        if 0 <= self.current_step_idx < len(self.steps):
            return self.steps[self.current_step_idx]
        return None

    def advance(self) -> PlanStep | None:
        """Mark current done, move to next step. Returns next step or None if plan complete."""
        self.current_step_idx += 1
        step = self.current_step
        if step:
            step.status = "in_progress"
            return step
        self.status = "completed"
        return None

    def mark_current_complete(self, result: str = ""):
        step = self.current_step
        if step:
            step.status = "completed"
            step.result = result

    def mark_current_failed(self, error: str = ""):
        step = self.current_step
        if step:
            step.status = "failed"
            step.result = error

    def is_complete(self) -> bool:
        return self.current_step_idx >= len(self.steps)

    def to_dict(self) -> dict:
        return {
            "task": self.task,
            "steps": [
                {
                    "id": s.id,
                    "description": s.description,
                    "status": s.status,
                    "complexity": s.complexity,
                }
                for s in self.steps
            ],
            "status": self.status,
            "current_step": self.current_step_idx,
        }

    def get_context_string(self) -> str:
        """Compact plan representation for system prompt injection."""
        icons = {"pending": "○", "in_progress": "▶", "completed": "✓", "failed": "✗"}
        lines = [f"Plan: {self.task[:120]}"]
        for s in self.steps:
            lines.append(
                f"  {icons.get(s.status, '○')} Step {s.id} [{s.complexity}]: {s.description}"
            )
        step = self.current_step
        if step:
            lines.append(f"\nNOW EXECUTE step {step.id}: {step.description}")
            if step.tools_hint:
                lines.append(f"Suggested tools: {', '.join(step.tools_hint)}")
        return "\n".join(lines)


# --- Complexity detection heuristics ---

_MULTI_STEP_KW = [
    "потом",
    "затем",
    "после этого",
    "далее",
    "следующим шагом",
    "во-первых",
    "во-вторых",
    "сначала",
    "а потом",
    "и ещё",
    "then",
    "after that",
    "next",
    "first",
    "finally",
    "also",
    "и отправь",
    "и сохрани",
    "и создай",
    "и удали",
    "и открой",
    "а также",
    "плюс ещё",
    "кроме того",
]

_COMPLEX_PATTERNS = [
    "исследуй",
    "проанализируй и",
    "собери информацию",
    "сравни",
    "составь отчёт",
    "подготовь обзор",
    "research",
    "analyze and",
    "compare",
    "prepare",
    "compile",
    "напиши и протестируй",
    "создай и настрой",
]

_ACTION_VERBS_RU = [
    "открой",
    "закрой",
    "найди",
    "создай",
    "удали",
    "отправь",
    "сохрани",
    "запусти",
    "проверь",
    "обнови",
    "напиши",
    "скачай",
    "установи",
    "настрой",
    "собери",
    "исследуй",
    "проанализируй",
    "сравни",
    "подготовь",
    "составь",
    "оптимизируй",
    "разберись",
]

# Analysis/read-only verbs — tasks using ONLY these are NOT multi-step
_SIMPLE_TASK_PATTERNS = [
    "посмотри",
    "прочитай",
    "покажи",
    "расскажи",
    "объясни",
    "проверь",
    "оцени",
    "разберись",
    "что такое",
    "what is",
    "show me",
    "look at",
    "read",
    "explain",
    "tell me",
    "check",
    "review",
    "describe",
    "как устроен",
    "как работает",
    "что можно",
    "что нужно",
    "опиши",
]


def complexity_to_routing(complexity: str) -> tuple[int, bool]:
    """Map step complexity to (max_tier, prefer_light)."""
    if complexity == "heavy":
        return (1, False)
    if complexity == "light":
        return (3, True)
    return (2, False)  # medium


_PLAN_GEN_PROMPT = """Break this task into 2-5 concrete steps. Each step = one clear action.
For each step, classify "complexity":
- "heavy": deep reasoning, code writing, analysis, creative synthesis
- "medium": structured search, comparison, summarization
- "light": simple lookup (weather, time, single read, basic API call)
Return ONLY valid JSON:
{{"steps": [{{"description": "what to do", "tools_hint": ["tool_name"], "complexity": "medium"}}]}}

Available tools: {tools}
Task: {task}"""


class AgentPlanner:
    """Detects complex tasks and generates structured execution plans."""

    def __init__(self, min_length: int = 80, llm_gateway=None):
        self.min_length = min_length
        self._llm_gateway = llm_gateway

    def set_llm_gateway(self, llm_gateway) -> None:
        self._llm_gateway = llm_gateway

    def should_plan(self, text: str, task_type: TaskType) -> bool:
        """Heuristic complexity check — no LLM cost."""
        if task_type == TaskType.VISION:
            return False

        text_lower = text.lower()

        # Multi-step keywords — strong sequential signal, always plan
        if any(kw in text_lower for kw in _MULTI_STEP_KW):
            return True

        # Check action verbs
        matched_verbs = [v for v in _ACTION_VERBS_RU if v in text_lower]
        verb_count = len(matched_verbs)

        # Short message with <= 2 verbs — likely simple
        if len(text) < 200 and verb_count <= 2:
            return False

        # All matched verbs are simple analysis patterns — not a multi-step task
        if verb_count >= 2:
            simple_count = sum(
                1
                for v in matched_verbs
                if any(p in v or v in p for p in _SIMPLE_TASK_PATTERNS)
            )
            if simple_count == verb_count:
                # Also check if any simple pattern matches the full text
                if any(p in text_lower for p in _SIMPLE_TASK_PATTERNS):
                    return False
            return True

        # Below: length-gated checks
        if len(text) < self.min_length:
            return False

        # Complex task patterns
        if any(p in text_lower for p in _COMPLEX_PATTERNS):
            return True

        # Long reasoning/coding with multiple sentences
        sentences = [
            s.strip() for s in re.split(r"[.!?\n]", text) if len(s.strip()) > 10
        ]
        if len(sentences) >= 3 and task_type in (TaskType.CODING, TaskType.REASONING):
            return True

        return False

    async def create_plan(
        self, text: str, provider, model: str, tool_names: list[str]
    ) -> AgentPlan | None:
        """Generate plan via lightweight LLM call. Returns None on failure."""
        if self._llm_gateway is None:
            logger.warning("Plan generation skipped: no llm gateway")
            return None
        # Use high-tier model for task decomposition
        decomposition_model = DECOMPOSITION_MODEL if "decompos" in text.lower() else model
        
        prompt = _PLAN_GEN_PROMPT.format(
            tools=", ".join(tool_names[:25]),
            task=text[:500],
        )
        messages = [
            Message(
                role="system", content="You are a task planner. Return only valid JSON."
            ),
            Message(role="user", content=prompt),
        ]

        try:
            result_tuple = await self._llm_gateway.complete(
                messages,
                TaskType.REASONING,
                provider=provider,
                model=decomposition_model,
                prefer_light=False,
                max_tier=1,
                purpose="planner_create_plan",
            )
            result: CompletionResult | None = result_tuple[0]
            if result is None:
                return None
            content = result.content.strip()

            # Extract JSON from markdown code blocks if wrapped
            md_match = re.search(r"```(?:json)?\s*(.*?)```", content, re.DOTALL)
            if md_match:
                content = md_match.group(1).strip()

            data = json.loads(content)
            steps_data = data.get("steps", [])

            if not steps_data or len(steps_data) > 7:
                return None

            steps = []
            for i, s in enumerate(steps_data):
                complexity = s.get("complexity", "medium")
                if complexity not in ("heavy", "medium", "light"):
                    complexity = "medium"
                steps.append(
                    PlanStep(
                        id=i + 1,
                        description=s.get("description", f"Step {i + 1}"),
                        tools_hint=s.get("tools_hint", []),
                        complexity=complexity,
                    )
                )

            plan = AgentPlan(task=text[:200], steps=steps)
            plan.steps[0].status = "in_progress"
            logger.info(f"Plan created: {len(steps)} steps for '{text[:60]}'")
            return plan

        except Exception as e:
            logger.warning(f"Plan generation failed: {e}")
            return None

    # --- Parallel planning ---

    _CONJUNCTION_MARKERS = [
        "и ",
        " и ",
        " а также",
        " плюс ",
        " plus ",
        " and ",
        " also ",
        " as well as ",
    ]

    def should_parallelize(self, text: str, task_type: TaskType) -> bool:
        """Stricter than should_plan(): needs conjunction/list marker AND action verbs."""
        if task_type == TaskType.VISION:
            return False
        text_lower = text.lower()

        # Simple analysis task — never parallelize
        if len(text) < 200 and any(p in text_lower for p in _SIMPLE_TASK_PATTERNS):
            return False

        has_conjunction = any(m in text_lower for m in self._CONJUNCTION_MARKERS)
        list_items = re.findall(r"(?:^|\n)\s*(?:\d+[.)]\s|-\s|\*\s)", text)
        has_list = len(list_items) >= 2

        if not has_conjunction and not has_list:
            return False

        matched_verbs = [v for v in _ACTION_VERBS_RU if v in text_lower]
        en_verbs = ["check", "get", "find", "search", "open", "show", "tell"]
        matched_verbs += [v for v in en_verbs if v in text_lower]
        verb_count = len(matched_verbs)

        if verb_count < 2:
            return False

        # All verbs are simple patterns — no parallelism needed
        simple_count = sum(
            1
            for v in matched_verbs
            if any(p in v or v in p for p in _SIMPLE_TASK_PATTERNS)
        )
        if simple_count == verb_count:
            return False

        return True

    def should_use_loop(self, text: str, task_type: TaskType) -> bool:
        """Detect if the task explicitly requests an agentic loop execution."""
        if task_type == TaskType.VISION:
            return False
        text_lower = text.lower()
        return any(kw in text_lower for kw in _LOOP_EXPLICIT_KW)

    async def create_parallel_plan(
        self, text: str, provider, model: str, tool_names: list[str]
    ) -> "ParallelPlan | None":
        """Generate parallel plan via LLM. Returns None if no parallelism or on failure."""
        if self._llm_gateway is None:
            logger.warning("Parallel plan generation skipped: no llm gateway")
            return None
        prompt = _PARALLEL_PLAN_PROMPT.format(
            tools=", ".join(tool_names[:25]),
            task=text[:500],
        )
        messages = [
            Message(
                role="system", content="You are a task planner. Return only valid JSON."
            ),
            Message(role="user", content=prompt),
        ]

        try:
            result_tuple = await self._llm_gateway.complete(
                messages,
                TaskType.REASONING,
                provider=provider,
                model=model,
                prefer_light=False,
                max_tier=1,
                purpose="planner_create_parallel_plan",
            )
            result: CompletionResult | None = result_tuple[0]
            if result is None:
                return None
            content = result.content.strip()

            md_match = re.search(r"```(?:json)?\s*(.*?)```", content, re.DOTALL)
            if md_match:
                content = md_match.group(1).strip()

            data = json.loads(content)
            groups_data = data.get("groups", [])

            if not groups_data or len(groups_data) > 5:
                return None

            groups = []
            step_id = 1
            for gi, gd in enumerate(groups_data):
                steps_data = gd.get("steps", [])
                if not steps_data:
                    continue
                steps = []
                for sd in steps_data[:4]:
                    complexity = sd.get("complexity", "medium")
                    if complexity not in ("heavy", "medium", "light"):
                        complexity = "medium"
                    steps.append(
                        ParallelPlanStep(
                            id=step_id,
                            description=sd.get("description", f"Step {step_id}"),
                            group_id=gi + 1,
                            tools_hint=sd.get("tools_hint", []),
                            complexity=complexity,
                        )
                    )
                    step_id += 1
                groups.append(ExecutionGroup(id=gi + 1, steps=steps))

            plan = ParallelPlan(task=text[:200], groups=groups)

            if not plan.has_parallelism:
                logger.info("Parallel plan has no parallelism, skipping")
                return None

            logger.info(
                f"Parallel plan created: {len(groups)} groups, {plan.total_steps} steps"
            )
            return plan

        except Exception as e:
            logger.warning(f"Parallel plan generation failed: {e}")
            return None


@dataclass
class ParallelPlanStep:
    id: int
    description: str
    group_id: int
    tools_hint: list[str] = field(default_factory=list)
    persona: str = "default"
    status: str = "pending"  # pending, in_progress, completed, failed
    result: str = ""
    error: str = ""
    complexity: str = "medium"  # heavy, medium, light


@dataclass
class ExecutionGroup:
    id: int
    steps: list[ParallelPlanStep] = field(default_factory=list)

    @property
    def is_complete(self) -> bool:
        return all(s.status in ("completed", "failed") for s in self.steps)


@dataclass
class ParallelPlan:
    task: str
    groups: list[ExecutionGroup] = field(default_factory=list)
    task_hash: str = ""

    @property
    def has_parallelism(self) -> bool:
        return any(len(g.steps) > 1 for g in self.groups)

    @property
    def total_steps(self) -> int:
        return sum(len(g.steps) for g in self.groups)

    def to_dict(self) -> dict:
        return {
            "task": self.task,
            "groups": [
                {
                    "id": g.id,
                    "steps": [
                        {
                            "id": s.id,
                            "description": s.description,
                            "status": s.status,
                            "group_id": s.group_id,
                            "complexity": s.complexity,
                        }
                        for s in g.steps
                    ],
                }
                for g in self.groups
            ],
        }


_LOOP_EXPLICIT_KW = [
    "агентная петля",
    "агентн петл",
    "мультиагент",
    "multi-agent",
    "agent loop",
    "запусти агентов",
    "команда агентов",
    "несколько агентов",
    "multiple agents",
    "agent team",
    "agent swarm",
    "agentic loop",
    # extended triggers
    "используй агентов",
    "создай параллелизацию",
    "параллельно агент",
    "оркестрируй",
    "оркестрацию",
    "swarm",
    "параллельные агенты",
    "агентами",
    "use agents",
    "spawn agents",
    "orchestrate",
    "parallel agents",
    "team of agents",
]

_PARALLEL_PLAN_PROMPT = """Analyze this task and split it into groups of steps.
Steps WITHIN a group can run in PARALLEL (they are independent).
Groups run SEQUENTIALLY (group 2 waits for group 1).

For each step, classify "complexity":
- "heavy": deep reasoning, code writing, analysis, creative synthesis
- "medium": structured search, comparison, summarization
- "light": simple lookup (weather, time, single read, basic API call)

Return ONLY valid JSON:
{{"groups": [
  {{"steps": [{{"description": "what to do", "tools_hint": ["tool_name"], "complexity": "medium"}}]}}
]}}

Rules:
- If steps are independent (e.g. check weather AND check crypto) → same group
- If step B needs result of step A → different groups (A in earlier group)
- 1-3 groups, 1-4 steps per group
- Each step = one clear action with one tool

Available tools: {tools}
Task: {task}"""
