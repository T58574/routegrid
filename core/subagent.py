"""Parallel sub-agent coordination for complex multi-step tasks."""

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

import yaml

from providers.base import Message, CompletionResult, TaskType
from core.router import ProviderRouter
from core.planner import complexity_to_routing
from tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

# Limit for individual tool result text in sub-agent messages
_TOOL_RESULT_LIMIT = 2000

_PERSONAS_FALLBACK: dict[str, dict] = {
    "default": {
        "prompt": (
            "You are a focused sub-agent. Complete ONLY this specific task.\n"
            "Use tools as needed. Be concise. Return the final answer as plain text."
        ),
        "tools": None,
    },
    "researcher": {
        "prompt": (
            "You are a research sub-agent. Your job is to READ and GATHER information.\n"
            "You CANNOT modify files or run dangerous commands. Only read, search, and analyze.\n"
            "When reading web pages, prefer fetch_webpage_jina over fetch_webpage.\n"
            "Return findings as structured text."
        ),
        "tools": {
            "read_file",
            "list_project",
            "web_search",
            "fetch_webpage",
            "fetch_webpage_jina",
            "list_directory",
        },
    },
    "executor": {
        "prompt": (
            "You are an executor sub-agent. Your job is to TAKE ACTION and MAKE CHANGES.\n"
            "Use edit_file to modify code, execute_shell for commands. Be precise and careful.\n"
            "Return a summary of what you changed."
        ),
        "tools": None,
    },
    "verifier": {
        "prompt": (
            "You are a verification sub-agent. Your job is to CHECK and VALIDATE.\n"
            "Read files, run tests, check outputs. Report pass/fail with details.\n"
            "Do NOT modify any files."
        ),
        "tools": {"read_file", "list_project", "execute_shell", "list_directory"},
    },
}


def load_personas(path: str) -> dict[str, dict]:
    """Load agent personas from YAML file. Falls back to hardcoded defaults on any error."""
    try:
        with open(path, encoding="utf-8") as f:
            data = yaml.safe_load(f)
        raw: dict = data.get("personas", {})
        personas: dict[str, dict] = {}
        for name, cfg in raw.items():
            tools = cfg.get("tools")
            personas[name] = {
                "prompt": cfg.get("prompt", "").strip(),
                "tools": set(tools) if tools is not None else None,
                "max_rounds": cfg.get("max_rounds"),
                "tier": cfg.get("tier", 2),
            }
        if not personas:
            raise ValueError("Empty personas config")
        logger.debug("Loaded %d personas from %s", len(personas), path)
        return personas
    except Exception as e:
        logger.warning("Failed to load personas from %s: %s — using defaults", path, e)
        return _PERSONAS_FALLBACK


_AGENTS_YAML = os.path.join(os.path.dirname(__file__), "..", "data", "agents.yaml")
_PERSONAS: dict[str, dict] = load_personas(_AGENTS_YAML)


@dataclass
class SubAgentResult:
    step_id: int
    description: str
    status: str = "pending"  # pending, completed, failed, timeout, max_rounds
    output: str = ""
    tools_used: list[str] = field(default_factory=list)
    error: str = ""
    tokens_used: int = 0
    elapsed_seconds: float = 0.0


def _get_workspace_context() -> str:
    """Build workspace context string for sub-agent system prompts."""
    try:
        from tools.file_management import get_workspace

        ws = get_workspace()
        if ws:
            return (
                f"\n\nWORKSPACE: {ws}\n"
                f"All file tools (read_file, edit_file, list_project, create_file, list_directory) "
                f"resolve relative paths to this directory. Use relative paths like 'src/main.py' "
                f"or absolute paths within {ws}. Shell cwd is also set to this directory."
            )
    except Exception:
        logger.debug("Failed to get workspace context", exc_info=True)
    return ""


class SubAgent:
    """Lightweight agent: system prompt + task + tools + max_rounds LLM loops."""

    def __init__(
        self,
        step_id: int,
        description: str,
        router: ProviderRouter,
        tool_registry: ToolRegistry,
        semaphore: asyncio.Semaphore,
        llm_gateway=None,
        max_rounds: int = 5,
        timeout: int = 120,
        on_event: Optional[Callable] = None,
        persona: str = "default",
        max_tier: int = 3,
        prefer_light: bool = True,
        task_type: TaskType = TaskType.CHAT,
    ):
        self.step_id = step_id
        self.description = description
        self.router = router
        self.tools = tool_registry
        self.semaphore = semaphore
        self.llm_gateway = llm_gateway
        self.max_rounds = max_rounds
        self.timeout = timeout
        self.on_event = on_event
        self.persona = persona if persona in _PERSONAS else "default"
        # Persona tier constrains model selection: lower tier = stronger model needed.
        # Use the stricter (lower) of caller's max_tier and persona's tier.
        # E.g. caller says max_tier=2, persona says tier=1 → use 1 (needs strong model).
        persona_tier = _PERSONAS[self.persona].get("tier", 2)
        self.max_tier = min(max_tier, persona_tier) if persona_tier else max_tier
        self.prefer_light = prefer_light and persona_tier >= 3
        self.task_type = task_type
        # Apply persona-level max_rounds override if caller didn't specify one explicitly
        persona_max_rounds = _PERSONAS[self.persona].get("max_rounds")
        if persona_max_rounds is not None and max_rounds == 5:  # 5 is the default
            self.max_rounds = persona_max_rounds
        self.messages: list[Message] = []
        self._tools_used: list[str] = []
        self._tokens = 0

    def _emit(self, event_type: str, **kwargs):
        if self.on_event:
            try:
                self.on_event({"type": event_type, "step_id": self.step_id, **kwargs})
            except Exception as e:
                logger.debug(f"Event emit failed: {e}")

    async def execute(self) -> SubAgentResult:
        """Run mini agent loop. Returns SubAgentResult."""
        t0 = time.monotonic()
        logger.info(
            f"SubAgent step {self.step_id}: max_tier={self.max_tier}, prefer_light={self.prefer_light}"
        )
        self._emit("subagent_start", description=self.description)

        persona_cfg = _PERSONAS[self.persona]
        workspace_ctx = _get_workspace_context()
        system = f"{persona_cfg['prompt']}{workspace_ctx}\nTask: {self.description}"
        self.messages = [
            Message(role="system", content=system),
            Message(role="user", content=self.description),
        ]

        tools_schema = self.tools.get_openai_schema(user_message=self.description)
        # Filter tools by persona whitelist
        if persona_cfg["tools"] is not None:
            allowed = persona_cfg["tools"]
            tools_schema = [t for t in tools_schema if t["function"]["name"] in allowed]

        try:
            result = await asyncio.wait_for(
                self._loop(tools_schema), timeout=self.timeout
            )
            result.elapsed_seconds = time.monotonic() - t0
            self._emit(
                "subagent_complete", status=result.status, output=result.output[:200]
            )
            return result
        except asyncio.TimeoutError:
            elapsed = time.monotonic() - t0
            self._emit("subagent_error", error="timeout")
            return SubAgentResult(
                step_id=self.step_id,
                description=self.description,
                status="timeout",
                error=f"Timed out after {self.timeout}s",
                tools_used=self._tools_used,
                tokens_used=self._tokens,
                elapsed_seconds=elapsed,
            )
        except Exception as e:
            elapsed = time.monotonic() - t0
            self._emit("subagent_error", error=str(e))
            return SubAgentResult(
                step_id=self.step_id,
                description=self.description,
                status="failed",
                error=str(e),
                tools_used=self._tools_used,
                tokens_used=self._tokens,
                elapsed_seconds=elapsed,
            )

    async def _loop(self, tools_schema: list[dict]) -> SubAgentResult:
        """Inner agent loop with LLM calls gated by semaphore."""
        for round_num in range(self.max_rounds):
            route = self.router.select_provider(
                self.task_type,
                prefer_light=self.prefer_light,
                needs_tools=bool(tools_schema),
                max_tier=self.max_tier,
            )
            if not route:
                return SubAgentResult(
                    step_id=self.step_id,
                    description=self.description,
                    status="failed",
                    error="No provider available",
                    tools_used=self._tools_used,
                    tokens_used=self._tokens,
                )

            provider, model = route
            if self.llm_gateway is None:
                return SubAgentResult(
                    step_id=self.step_id,
                    description=self.description,
                    status="failed",
                    error="No llm gateway configured",
                    tools_used=self._tools_used,
                    tokens_used=self._tokens,
                )

            async with self.semaphore:
                try:
                    completion_tuple = await self.llm_gateway.complete(
                        self.messages,
                        self.task_type,
                        tools_schema=tools_schema if tools_schema else None,
                        provider=provider,
                        model=model,
                        prefer_light=self.prefer_light,
                        max_tier=self.max_tier,
                        purpose="subagent_round",
                    )
                    completion: CompletionResult | None = completion_tuple[0]
                    if completion is None:
                        raise RuntimeError("No provider available")
                    self._tokens += completion.input_tokens + completion.output_tokens
                except Exception as e:
                    route2 = self.router.select_provider(
                        self.task_type,
                        prefer_light=self.prefer_light,
                        needs_tools=bool(tools_schema),
                        max_tier=self.max_tier,
                    )
                    if not route2:
                        return SubAgentResult(
                            step_id=self.step_id,
                            description=self.description,
                            status="failed",
                            error=f"Provider failed: {e}",
                            tools_used=self._tools_used,
                            tokens_used=self._tokens,
                        )
                    provider2, model2 = route2
                    try:
                        completion_tuple = await self.llm_gateway.complete(
                            self.messages,
                            self.task_type,
                            tools_schema=tools_schema if tools_schema else None,
                            provider=provider2,
                            model=model2,
                            prefer_light=self.prefer_light,
                            max_tier=self.max_tier,
                            purpose="subagent_round_retry",
                        )
                        completion = completion_tuple[0]
                        if completion is None:
                            raise RuntimeError("No provider available")
                        self._tokens += (
                            completion.input_tokens + completion.output_tokens
                        )
                    except Exception as e2:
                        return SubAgentResult(
                            step_id=self.step_id,
                            description=self.description,
                            status="failed",
                            error=f"Fallback provider failed: {e2}",
                            tools_used=self._tools_used,
                            tokens_used=self._tokens,
                        )

            if not completion.tool_calls:
                return SubAgentResult(
                    step_id=self.step_id,
                    description=self.description,
                    status="completed",
                    output=completion.content,
                    tools_used=self._tools_used,
                    tokens_used=self._tokens,
                )

            self.messages.append(
                Message(
                    role="assistant",
                    content=completion.content or "",
                    tool_calls=completion.tool_calls,
                )
            )

            for tc in completion.tool_calls:
                func_name = tc["function"]["name"]
                try:
                    args = json.loads(tc["function"]["arguments"])
                except (json.JSONDecodeError, TypeError):
                    args = {}

                self._emit("subagent_tool", tool=func_name)
                self._tools_used.append(func_name)

                try:
                    tool_result = await asyncio.wait_for(
                        self.tools.execute(func_name, args), timeout=30
                    )
                except asyncio.TimeoutError:
                    tool_result = f"Error: tool {func_name} timed out"
                    logger.warning(
                        "SubAgent[step=%s] tool %s timed out after 30s",
                        self.step_id,
                        func_name,
                    )
                except Exception as e:
                    tool_result = f"Error: {e}"
                    logger.error(
                        "SubAgent[step=%s] tool %s failed: %s",
                        self.step_id,
                        func_name,
                        e,
                    )

                result_str = str(tool_result)
                if result_str.startswith("Error"):
                    logger.warning(
                        "SubAgent[step=%s] tool %s returned error: %s",
                        self.step_id,
                        func_name,
                        result_str[:200],
                    )
                if len(result_str) > _TOOL_RESULT_LIMIT:
                    result_str = result_str[:_TOOL_RESULT_LIMIT] + "\n... [truncated]"
                self.messages.append(
                    Message(role="tool", content=result_str, tool_call_id=tc["id"])
                )

        return SubAgentResult(
            step_id=self.step_id,
            description=self.description,
            status="max_rounds",
            output="Max rounds reached. "
            + (self.messages[-1].content if self.messages else ""),
            tools_used=self._tools_used,
            tokens_used=self._tokens,
        )


class SubAgentCoordinator:
    """Runs execution groups: groups sequentially, steps within a group concurrently."""

    def __init__(
        self,
        router: ProviderRouter,
        tool_registry: ToolRegistry,
        llm_gateway=None,
        max_concurrent: int = 3,
        max_rounds: int = 5,
        timeout: int = 120,
        on_event: Optional[Callable] = None,
    ):
        self.router = router
        self.tools = tool_registry
        self.llm_gateway = llm_gateway
        self.semaphore = asyncio.Semaphore(max_concurrent)
        self.max_rounds = max_rounds
        self.timeout = timeout
        self.on_event = on_event

    async def execute(self, parallel_plan) -> list[SubAgentResult]:
        """Execute a ParallelPlan. Returns all results."""
        all_results: list[SubAgentResult] = []

        for group in parallel_plan.groups:
            agents = []
            for step in group.steps:
                step_max_tier, step_prefer_light = complexity_to_routing(
                    getattr(step, "complexity", "medium")
                )
                agents.append(
                    SubAgent(
                        step_id=step.id,
                        description=step.description,
                        router=self.router,
                        tool_registry=self.tools,
                        semaphore=self.semaphore,
                        llm_gateway=self.llm_gateway,
                        max_rounds=self.max_rounds,
                        timeout=self.timeout,
                        on_event=self.on_event,
                        persona=getattr(step, "persona", "default"),
                        max_tier=step_max_tier,
                        prefer_light=step_prefer_light,
                        task_type=TaskType.CHAT,
                    )
                )

            results = await asyncio.gather(
                *(a.execute() for a in agents),
                return_exceptions=True,
            )

            for i, r in enumerate(results):
                step = group.steps[i]
                if isinstance(r, Exception):
                    all_results.append(
                        SubAgentResult(
                            step_id=step.id,
                            description=step.description,
                            status="failed",
                            error=str(r),
                        )
                    )
                else:
                    step.status = r.status
                    step.result = r.output[:500] if r.output else ""
                    step.error = r.error
                    all_results.append(r)

        return all_results


class ResultAggregator:
    """Merges sub-agent results into a synthesis prompt for final LLM call."""

    @staticmethod
    def build_synthesis_prompt(task: str, results: list[SubAgentResult]) -> str:
        parts = [
            "Synthesize the sub-task results into one unified, natural response for the user. "
            "CRITICAL RULES:\n"
            "- Go straight to the answer content.\n"
            "- Never narrate your synthesis process.\n"
            "- Never produce status-report headers ('Общий статус:', 'Статус интеграции:', "
            "'Overall result:', 'Partially successful').\n"
            "- Do NOT classify the outcome as success/failure/partial — just give the answer.\n"
            "- No 'We received…', 'Synthesizing…', 'Based on agent results…'.",
            f"\nOriginal request: {task}\n",
            "Sub-task results:",
        ]

        for r in results:
            if r.status == "completed" and r.output:
                parts.append(f"\n[Step {r.step_id}: {r.description}]")
                parts.append(r.output[:1500])
            elif r.status in ("failed", "timeout"):
                parts.append(
                    f"\n[Step {r.step_id}: {r.description}] — FAILED: {r.error}"
                )

        parts.append(
            "\nCombine all successful results into one coherent response. "
            "If some steps failed, note it briefly at the end — do not let failures dominate the answer. "
            "ALWAYS respond in Russian. Final answer must be in Russian."
        )
        return "\n".join(parts)
