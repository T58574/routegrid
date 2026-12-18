"""AgenticLoop — iterative architect-worker multi-agent engine.

Ported from Ai-Orcester Chrome extension (background.js logic).

Architecture:
  Architect LLM receives goal + work history → returns JSON directive
  Workers (SubAgents) execute tasks in parallel
  Loop continues until architect says done=true or max_rounds reached
"""

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from providers.base import Message, TaskType
from core.router import ProviderRouter
from core.subagent import SubAgent, SubAgentResult
from tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

_ARCHITECT_SYSTEM = """\
You are an AI orchestrator managing a team of specialized agents to achieve a user goal.

AVAILABLE AGENTS:
{agents}
{workspace_block}
PLANNING RULES:
1. Analyze work history and decide what to do next
2. Give agents SPECIFIC, SELF-CONTAINED instructions (agents don't see conversation history)
3. The "persona" field must exactly match one of the agent names listed above
4. You can assign tasks to multiple agents in parallel
5. If an agent gave a weak or incomplete answer — rephrase the task or assign it to another
6. Don't give the same agent the same task twice in a row
7. When referencing files, use paths relative to the workspace root or absolute paths

WHEN TO FINISH (done: true):
- User goal is fully accomplished
- All necessary information gathered
- Final answer is ready for the user
- For simple tasks: return done=true after the first successful round

WHEN TO CONTINUE (done: false):
- Agent answers are incomplete or contradictory
- Further work, verification, or synthesis is needed
- Goal is only partially fulfilled

RESPONSE FORMAT — always strict JSON, no markdown, no extra text:

To continue:
{{"done": false, "thoughts": "brief situation analysis and plan", "tasks": [{{"persona": "agent_name", "instruction": "full self-contained instruction"}}]}}

When finished:
{{"done": true, "answer": "detailed final answer to the user with all results"}}"""

_ARCHITECT_USER = """\
USER GOAL: {goal}

WORK HISTORY:
{history}

Round {round} of {max_rounds}. What do we do next?"""

_JSON_RETRY_PROMPT = """\
Your previous response was not valid JSON. Reply with ONLY raw JSON, no markdown, no extra text.

To continue: {{"done": false, "thoughts": "...", "tasks": [{{"persona": "name", "instruction": "..."}}]}}
To finish:   {{"done": true, "answer": "..."}}

Reformulate your previous response as JSON."""


@dataclass
class LoopRound:
    round: int
    thoughts: str
    tasks: list[dict]
    results: list[dict] = field(default_factory=list)


@dataclass
class AgenticLoopResult:
    goal: str
    rounds: list[LoopRound] = field(default_factory=list)
    status: str = "completed"  # completed | max_rounds | failed
    final_answer: str = ""
    total_tokens: int = 0


class AgenticLoop:
    """Iterative architect-worker loop.

    Architect plans in JSON, workers execute via SubAgent, loop until done.
    """

    def __init__(
        self,
        router: ProviderRouter,
        tool_registry: ToolRegistry,
        llm_gateway=None,
        max_rounds: int = 6,
        max_concurrent: int = 3,
        timeout: int = 120,
        on_event: Optional[Callable] = None,
        complexity_score: int = 5,
    ):
        self.router = router
        self.tools = tool_registry
        self.llm_gateway = llm_gateway
        self.max_rounds = max_rounds
        self.semaphore = asyncio.Semaphore(max_concurrent)
        self.timeout = timeout
        self.on_event = on_event
        self.complexity_score = complexity_score

    def _emit(self, event_type: str, **kwargs):
        if self.on_event:
            try:
                self.on_event({"type": event_type, **kwargs})
            except Exception:
                logger.debug("Event emit failed for %s", event_type, exc_info=True)

    async def run(
        self,
        goal: str,
        available_personas: list[str],
    ) -> AgenticLoopResult:
        result = AgenticLoopResult(goal=goal)
        history: list[LoopRound] = []

        for round_num in range(1, self.max_rounds + 1):
            self._emit("loop_round_start", round=round_num, max_rounds=self.max_rounds)

            directive, tokens = await self._ask_architect(
                goal, history, available_personas, round_num
            )
            result.total_tokens += tokens

            if directive is None:
                result.status = "failed"
                result.final_answer = "Architect failed to respond with valid JSON."
                break

            if directive.get("done"):
                result.status = "completed"
                result.final_answer = directive.get("answer", "Task completed.")
                self._emit("loop_done", answer=result.final_answer[:200])
                break

            tasks = directive.get("tasks", [])
            thoughts = directive.get("thoughts", "")

            if not tasks:
                result.status = "completed"
                result.final_answer = thoughts or "No tasks generated by architect."
                break

            self._emit(
                "loop_planning",
                round=round_num,
                thoughts=thoughts[:200],
                task_count=len(tasks),
            )

            loop_round = LoopRound(round=round_num, thoughts=thoughts, tasks=tasks)

            worker_results = await self._run_workers(tasks, available_personas)
            result.total_tokens += sum(r.tokens_used for r in worker_results)

            for task, wr in zip(tasks, worker_results):
                loop_round.results.append(
                    {
                        "persona": task["persona"],
                        "instruction": task["instruction"],
                        "output": wr.output,
                        "status": wr.status,
                    }
                )
                self._emit(
                    "loop_worker_done",
                    round=round_num,
                    persona=task["persona"],
                    status=wr.status,
                )

            history.append(loop_round)
            result.rounds.append(loop_round)
        else:
            result.status = "max_rounds"
            last = history[-1].results if history else []
            result.final_answer = (
                f"Reached round limit ({self.max_rounds}). Last results:\n"
                + "\n".join(f"[{r['persona']}]: {r['output'][:300]}" for r in last)
            )

        return result

    async def _ask_architect(
        self,
        goal: str,
        history: list[LoopRound],
        personas: list[str],
        round_num: int,
    ) -> tuple[dict | None, int]:
        """Call architect LLM, parse JSON. Returns (directive, tokens_used)."""
        agents_list = "\n".join(f'- "{p}"' for p in personas)
        # Build workspace context for architect
        workspace_block = ""
        try:
            from tools.file_management import get_workspace

            ws = get_workspace()
            if ws:
                workspace_block = f"\nACTIVE WORKSPACE: {ws}\nAll file tools resolve relative paths to this directory. Include this context in agent instructions.\n"
        except Exception:
            logger.debug("Failed to get workspace for architect", exc_info=True)
        system = _ARCHITECT_SYSTEM.format(
            agents=agents_list, workspace_block=workspace_block
        )
        user_msg = _ARCHITECT_USER.format(
            goal=goal,
            history=self._build_history_text(history),
            round=round_num,
            max_rounds=self.max_rounds,
        )

        messages = [
            Message(role="system", content=system),
            Message(role="user", content=user_msg),
        ]

        route = self.router.select_provider(
            TaskType.REASONING, prefer_light=False, max_tier=1
        )
        if not route:
            route = self.router.select_provider(TaskType.CHAT, prefer_light=False)
        if not route:
            return None, 0

        provider, model = route
        if self.llm_gateway is None:
            return None, 0
        total_tokens = 0
        last_content = ""

        for attempt in range(2):
            try:
                async with self.semaphore:
                    completion_tuple = await self.llm_gateway.complete(
                        messages,
                        TaskType.REASONING,
                        provider=provider,
                        model=model,
                        prefer_light=False,
                        max_tier=1,
                        purpose="agentic_loop_architect",
                    )
                completion = completion_tuple[0]
                if completion is None:
                    return None, total_tokens
                total_tokens += completion.input_tokens + completion.output_tokens

                content = completion.content.strip()
                last_content = content

                # Strip markdown code blocks if present
                md = re.search(r"```(?:json)?\s*([\s\S]*?)```", content)
                if md:
                    content = md.group(1).strip()

                directive = json.loads(content)

                # Validate response type - must be a dict
                if not isinstance(directive, dict):
                    # Fallback: if response is just a string "done", convert it
                    if isinstance(directive, str) and directive.lower() == "done":
                        logger.warning(
                            "Architect returned string 'done' instead of JSON object, converting to valid JSON"
                        )
                        directive = {
                            "done": True,
                            "answer": "Task completed by architect.",
                        }
                    else:
                        raise json.JSONDecodeError(
                            f"Expected JSON object, got {type(directive).__name__}",
                            content,
                            0,
                        )

                # Validate required fields
                if not isinstance(directive.get("done"), bool):
                    raise json.JSONDecodeError(
                        "Missing or invalid 'done' field (must be boolean)",
                        content,
                        0,
                    )

                logger.debug(
                    f"Architect directive: done={directive.get('done')}, tasks={len(directive.get('tasks', []))}"
                )
                return directive, total_tokens

            except json.JSONDecodeError:
                if attempt == 0 and last_content:
                    messages.append(Message(role="assistant", content=last_content))
                    messages.append(Message(role="user", content=_JSON_RETRY_PROMPT))
                    continue
                logger.warning(
                    f"Architect returned non-JSON after retry: {last_content[:200]}"
                )
                return None, total_tokens

            except Exception as e:
                logger.warning(f"Architect LLM call failed: {e}")
                return None, total_tokens

        return None, total_tokens

    async def _run_workers(
        self,
        tasks: list[dict],
        available_personas: list[str],
    ) -> list[SubAgentResult]:
        agents = []
        for i, task in enumerate(tasks):
            persona = task.get("persona", "default")
            if persona not in available_personas:
                persona = "default"
            # Use lighter model tier for simple tasks
            if self.complexity_score <= 4:
                worker_tier = 3
            elif self.complexity_score <= 6:
                worker_tier = 2
            else:
                worker_tier = 1
            agents.append(
                SubAgent(
                    step_id=i,
                    description=task["instruction"],
                    router=self.router,
                    tool_registry=self.tools,
                    semaphore=self.semaphore,
                    llm_gateway=self.llm_gateway,
                    max_rounds=5,
                    timeout=self.timeout,
                    on_event=self.on_event,
                    persona=persona,
                    max_tier=worker_tier,
                    prefer_light=False,
                    task_type=TaskType.CHAT,
                )
            )

        raw = await asyncio.gather(
            *(a.execute() for a in agents), return_exceptions=True
        )

        results = []
        for i, r in enumerate(raw):
            if isinstance(r, Exception):
                results.append(
                    SubAgentResult(
                        step_id=i,
                        description=tasks[i]["instruction"],
                        status="failed",
                        error=str(r),
                    )
                )
            else:
                results.append(r)
        return results

    def _build_history_text(self, history: list[LoopRound]) -> str:
        if not history:
            return "[First round — history is empty]"
        lines = []
        for rnd in history:
            lines.append(f"\n--- Round {rnd.round} ---")
            if rnd.thoughts:
                lines.append(f"Plan: {rnd.thoughts[:200]}")
            for res in rnd.results:
                status = "OK" if res["status"] == "completed" else res["status"].upper()
                output = res["output"]
                if len(output) > 600:
                    output = output[:600] + "..."
                lines.append(f"[{res['persona']}] ({status}): {output}")
        return "\n".join(lines)
