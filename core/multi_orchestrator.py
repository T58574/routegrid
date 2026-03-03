"""
Multi-Agent Orchestrator for NEXUS Web UI.

Backends:
- provider_api (native provider/model via NEXUS router)
- claude_code_cli (ClaudeBridge)
- codex_cli (CodexBridge)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, AsyncGenerator

import yaml

from core.claude_bridge import ClaudeBridge
from core.codex_bridge import CodexBridge
from core.router import ProviderRouter
from providers.base import Message, TaskType

logger = logging.getLogger(__name__)

_DEFAULT_ROLES = {
    "analyst": (
        "You analyze tasks deeply, identify assumptions, risks, and missing constraints. "
        "Return structured findings and recommendations."
    ),
    "architect": (
        "You design implementation plans and system architecture. "
        "Focus on interfaces, data flow, and migration safety."
    ),
    "builder": (
        "You implement practical solutions. Produce concrete, testable outputs."
    ),
    "reviewer": (
        "You review for bugs, regressions, security risks, and maintainability issues."
    ),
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


class MultiOrchestrator:
    """Runs multi-agent workflows for UI orchestration."""

    def __init__(self, router: ProviderRouter, roles_path: str):
        self.router = router
        self.roles_path = roles_path
        self._roles = self._load_roles()

    def _load_roles(self) -> dict[str, str]:
        try:
            with open(self.roles_path, encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            roles = data.get("roles") or {}
            parsed: dict[str, str] = {}
            for key, value in roles.items():
                if isinstance(value, str) and value.strip():
                    parsed[str(key)] = value.strip()
            if parsed:
                return parsed
        except Exception as e:
            logger.warning("Failed to load orchestrator roles from %s: %s", self.roles_path, e)
        return dict(_DEFAULT_ROLES)

    def list_roles(self) -> list[dict[str, str]]:
        return [{"id": rid, "prompt": prompt} for rid, prompt in self._roles.items()]

    def recommend_mode(self, goal: str) -> dict[str, str]:
        """Recommend the best orchestration mode for a given goal.

        Returns {"mode": "...", "reason": "...", "emoji": "..."}.
        """
        text = goal.lower().strip()
        if not text:
            return {"mode": "task_chain", "reason": "Default for empty goals", "emoji": "🔗"}

        # ── agentic loop: iterative refinement keywords ──
        loop_kw = [
            "доведи до", "улучш", "оптимизируй", "рефактор", "polish",
            "iterate", "refine", "review and fix", "проверь и исправь",
            "пока не", "until", "добейся", "идеал", "perfect",
            "напиши и проверь", "write and review", "fix until",
        ]
        if any(k in text for k in loop_kw):
            return {
                "mode": "agentic_loop",
                "reason": "Iterative refinement — Architect plans, Worker executes, Critic reviews in a loop",
                "emoji": "🔄",
            }

        # ── orchestration: parallel / independent tasks ──
        orch_kw = [
            " и ", " and ", "одновременно", "параллельно", "parallel",
            "simultaneously", "каждый", "each", "compare", "сравни",
            "разные подходы", "different approach", "с разных сторон",
        ]
        # require conjunction + multiple action hints
        conj_found = any(k in text for k in orch_kw)
        action_verbs = [
            "анализ", "проверь", "найди", "напиши", "сделай",
            "analyze", "check", "find", "write", "build", "test",
            "исследуй", "review", "scan", "search",
        ]
        verb_count = sum(1 for v in action_verbs if v in text)
        if conj_found and verb_count >= 2:
            return {
                "mode": "orchestration",
                "reason": "Independent subtasks in parallel — results synthesized at the end",
                "emoji": "🎭",
            }

        # ── pipeline: staged with cumulative context ──
        pipe_kw = [
            "на основе", "based on", "с учётом", "учитывая",
            "этап", "stage", "phase", "фаза", "шаг за шагом",
            "step by step", "исследуй.*спроектируй", "research.*design",
            "сначала изучи", "first analyze", "then implement",
            "потом реализуй", "и на основе",
        ]
        if any(k in text for k in pipe_kw):
            return {
                "mode": "pipeline",
                "reason": "Multi-stage pipeline — each stage sees all previous results",
                "emoji": "🏭",
            }

        # ── task chain: sequential steps ──
        chain_kw = [
            "потом", "затем", "после этого", "далее", "then",
            "→", "->", "сначала", "first", "next", "finally",
            "1.", "2.", "3.",
        ]
        if any(k in text for k in chain_kw):
            return {
                "mode": "task_chain",
                "reason": "Sequential chain — each agent passes output to the next",
                "emoji": "🔗",
            }

        # ── fallback: task_chain for simple tasks, orchestration for complex ──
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

    # ── Smart Auto-Decomposition ──────────────────────────────────────

    _DECOMPOSE_SYSTEM = (
        "You are an expert AI orchestration planner. "
        "Your task is to analyze a user goal and produce the optimal multi-agent execution plan.\n\n"
        "Available backends:\n"
        "- provider_api: Fast LLM via API (Groq, Gemini, Mistral, etc). Best for analysis, planning, coding, review.\n"
        "- claude_code_cli: Claude Code CLI with file/shell access. Best for complex coding, architecture, file editing.\n"
        "- codex_cli: Codex CLI with sandbox execution. Best for code generation and execution in sandbox.\n\n"
        "Available roles: analyst, strategist, architect, planner, researcher, builder, reviewer, "
        "critic, summarizer, creative, validator, smart_architect\n\n"
        "Available modes:\n"
        "- task_chain: Sequential — each agent passes output to the next. For step-by-step tasks.\n"
        "- pipeline: Staged — each stage sees ALL previous results. For multi-stage analysis.\n"
        "- orchestration: Parallel — agents work simultaneously, results synthesized. For independent subtasks.\n"
        "- agentic_loop: Iterative — Planner→Worker→Critic loop until done. For iterative refinement.\n\n"
        "RULES:\n"
        "1. Create 2-6 agents depending on task complexity.\n"
        "2. Choose the mode that best fits the task structure.\n"
        "3. For agentic_loop, always create exactly 3 agents: planner, worker, critic.\n"
        "4. Use claude_code_cli or codex_cli for agents that need to modify files.\n"
        "5. Use provider_api for analysis, research, planning, review tasks.\n"
        "6. Give each agent a descriptive Russian name.\n"
        "7. Set max_rounds 1-5 for agentic_loop (higher for complex tasks).\n"
        "8. Provide a brief system_prompt in Russian for each agent explaining its specific sub-task.\n\n"
        "Return ONLY valid JSON (no markdown, no comments) with this exact structure:\n"
        '{"mode":"...","max_rounds":3,"reasoning":"why this decomposition (in Russian)",'
        '"agents":[{"name":"...","backend":"...","role":"...","system_prompt":"..."}]}'
    )

    async def auto_decompose(self, goal: str) -> dict[str, Any]:
        """Use an LLM to intelligently decompose a goal into agents and mode.

        Returns a dict with: mode, max_rounds, reasoning, agents[].
        """
        if not goal.strip():
            return self._fallback_decompose(goal)

        route = self.router.select_provider(
            TaskType.REASONING, prefer_light=False, needs_tools=False
        )
        if not route:
            logger.warning("auto_decompose: no provider available, using fallback")
            return self._fallback_decompose(goal)

        provider, model = route
        messages = [
            Message(role="system", content=self._DECOMPOSE_SYSTEM),
            Message(
                role="user",
                content=(
                    f"Analyze this goal and create the optimal multi-agent execution plan.\n\n"
                    f"GOAL:\n{goal}\n\n"
                    f"Return JSON only."
                ),
            ),
        ]
        try:
            result = await provider.complete(messages=messages, model=model, tools=None)
            text = (result.content or "").strip()
            # Extract JSON from response (handle markdown fences)
            json_match = re.search(r'\{[\s\S]*\}', text)
            if not json_match:
                logger.warning("auto_decompose: no JSON in LLM response, using fallback")
                return self._fallback_decompose(goal)
            parsed = json.loads(json_match.group())
            return self._validate_decomposition(parsed, goal)
        except Exception as e:
            logger.error("auto_decompose LLM call failed: %s", e, exc_info=True)
            return self._fallback_decompose(goal)

    def _validate_decomposition(self, data: dict[str, Any], goal: str) -> dict[str, Any]:
        """Validate and sanitize the LLM decomposition output."""
        valid_modes = {"task_chain", "pipeline", "orchestration", "agentic_loop"}
        valid_backends = {"provider_api", "claude_code_cli", "codex_cli"}
        valid_roles = set(self._roles.keys()) | {
            "analyst", "strategist", "architect", "planner",
            "researcher", "builder", "reviewer", "critic",
            "summarizer", "creative", "validator", "smart_architect",
        }

        mode = str(data.get("mode", "task_chain")).strip()
        if mode not in valid_modes:
            mode = "task_chain"

        max_rounds = data.get("max_rounds", 3)
        try:
            max_rounds = max(1, min(10, int(max_rounds)))
        except (ValueError, TypeError):
            max_rounds = 3

        reasoning = str(data.get("reasoning", "Автоматическая декомпозиция")).strip()

        raw_agents = data.get("agents", [])
        if not isinstance(raw_agents, list) or len(raw_agents) == 0:
            return self._fallback_decompose(goal)

        agents = []
        for i, raw in enumerate(raw_agents[:8]):  # max 8 agents
            if not isinstance(raw, dict):
                continue
            name = str(raw.get("name", f"Агент {i+1}")).strip() or f"Агент {i+1}"
            backend = str(raw.get("backend", "provider_api")).strip()
            if backend not in valid_backends:
                backend = "provider_api"
            role = str(raw.get("role", "analyst")).strip()
            if role not in valid_roles:
                role = "analyst"
            system_prompt = str(raw.get("system_prompt", "")).strip()
            agents.append({
                "id": f"auto_{i+1}",
                "name": name,
                "backend": backend,
                "role": role,
                "provider": "",
                "model": "",
                "system_prompt": system_prompt,
            })

        if not agents:
            return self._fallback_decompose(goal)

        # For agentic_loop, ensure exactly 3 agents
        if mode == "agentic_loop":
            if len(agents) < 3:
                while len(agents) < 3:
                    agents.append({
                        "id": f"auto_{len(agents)+1}",
                        "name": ["Планировщик", "Исполнитель", "Критик"][len(agents)],
                        "backend": "provider_api",
                        "role": ["planner", "builder", "critic"][len(agents)],
                        "provider": "",
                        "model": "",
                        "system_prompt": "",
                    })
            elif len(agents) > 3:
                agents = agents[:3]

        return {
            "mode": mode,
            "max_rounds": max_rounds,
            "reasoning": reasoning,
            "agents": agents,
            "auto": True,
        }

    def _fallback_decompose(self, goal: str) -> dict[str, Any]:
        """Keyword-based fallback when LLM is unavailable."""
        rec = self.recommend_mode(goal)
        mode = rec["mode"]
        reasoning = f"Автоподбор по ключевым словам: {rec['reason']}"

        text = goal.lower()

        # Detect task complexity
        has_code = any(k in text for k in (
            "код", "code", "напиши", "реализуй", "implement", "build",
            "создай", "сделай", "fix", "bug", "refactor", ".py", ".js",
            ".ts", "frontend", "backend", "api",
        ))
        has_analysis = any(k in text for k in (
            "анализ", "исследуй", "research", "analyze", "review",
            "проверь", "аудит", "audit", "найди", "search",
        ))
        has_design = any(k in text for k in (
            "спроектируй", "архитектур", "design", "plan", "структур",
        ))

        if mode == "agentic_loop":
            agents = [
                {"id": "auto_1", "name": "Планировщик", "backend": "provider_api",
                 "role": "planner", "provider": "", "model": "",
                 "system_prompt": "Создай детальный план выполнения задачи."},
                {"id": "auto_2", "name": "Исполнитель", "backend": "claude_code_cli" if has_code else "provider_api",
                 "role": "builder", "provider": "", "model": "",
                 "system_prompt": "Выполни план и предоставь конкретный результат."},
                {"id": "auto_3", "name": "Критик", "backend": "provider_api",
                 "role": "critic", "provider": "", "model": "",
                 "system_prompt": "Проверь результат на качество, ошибки и полноту."},
            ]
            return {"mode": mode, "max_rounds": 3, "reasoning": reasoning,
                    "agents": agents, "auto": True}

        agents = []
        idx = 1

        if has_analysis:
            agents.append({
                "id": f"auto_{idx}", "name": "Аналитик", "backend": "provider_api",
                "role": "analyst", "provider": "", "model": "",
                "system_prompt": "Проведи глубокий анализ задачи.",
            })
            idx += 1

        if has_design:
            agents.append({
                "id": f"auto_{idx}", "name": "Архитектор", "backend": "provider_api",
                "role": "architect", "provider": "", "model": "",
                "system_prompt": "Спроектируй решение и архитектуру.",
            })
            idx += 1

        if has_code:
            agents.append({
                "id": f"auto_{idx}", "name": "Разработчик", "backend": "claude_code_cli",
                "role": "builder", "provider": "", "model": "",
                "system_prompt": "Реализуй конкретный код и изменения.",
            })
            idx += 1

        # Always add reviewer
        agents.append({
            "id": f"auto_{idx}", "name": "Ревьюер", "backend": "provider_api",
            "role": "reviewer", "provider": "", "model": "",
            "system_prompt": "Проверь результат на ошибки и качество.",
        })

        if len(agents) < 2:
            agents.insert(0, {
                "id": "auto_0", "name": "Исследователь", "backend": "provider_api",
                "role": "researcher", "provider": "", "model": "",
                "system_prompt": "Изучи задачу и собери необходимую информацию.",
            })

        return {"mode": mode, "max_rounds": 3, "reasoning": reasoning,
                "agents": agents, "auto": True}

    def get_templates(self) -> list[dict[str, Any]]:
        return [
            {
                "id": "research-api",
                "name": "Research API Agent",
                "backend": "provider_api",
                "role": "analyst",
                "provider": "",
                "model": "",
            },
            {
                "id": "build-api",
                "name": "Build API Agent",
                "backend": "provider_api",
                "role": "builder",
                "provider": "",
                "model": "",
            },
            {
                "id": "claude-cli",
                "name": "Claude Code CLI Agent",
                "backend": "claude_code_cli",
                "role": "architect",
                "provider": "",
                "model": "",
            },
            {
                "id": "codex-cli",
                "name": "Codex CLI Agent",
                "backend": "codex_cli",
                "role": "builder",
                "provider": "",
                "model": "",
            },
        ]

    def _normalize_agents(self, agents: list[dict[str, Any]]) -> list[AgentSpec]:
        normalized: list[AgentSpec] = []
        for idx, raw in enumerate(agents or []):
            backend = str(raw.get("backend", "provider_api")).strip() or "provider_api"
            role = str(raw.get("role", "analyst")).strip() or "analyst"
            name = str(raw.get("name", "")).strip() or f"Agent {idx + 1}"
            normalized.append(
                AgentSpec(
                    id=str(raw.get("id") or f"agent-{idx + 1}"),
                    name=name,
                    backend=backend,
                    role=role,
                    provider=str(raw.get("provider", "")).strip(),
                    model=str(raw.get("model", "")).strip(),
                    system_prompt=str(raw.get("system_prompt", "")).strip(),
                )
            )
        return normalized

    async def run_stream(
        self,
        *,
        mode: str,
        goal: str,
        agents: list[dict[str, Any]],
        max_rounds: int = 3,
        apply_changes: bool = False,
        cli_settings: dict[str, Any] | None = None,
        run_id: str | None = None,
    ) -> AsyncGenerator[dict[str, Any], None]:
        run_id = str(run_id or uuid.uuid4())
        started_at = datetime.now(timezone.utc).isoformat()
        agent_specs = self._normalize_agents(agents)
        if not goal.strip():
            yield {"type": "error", "run_id": run_id, "message": "Goal is required"}
            return
        if not agent_specs:
            yield {"type": "error", "run_id": run_id, "message": "At least one agent is required"}
            return

        mode = (mode or "task_chain").strip()
        if mode not in {"task_chain", "pipeline", "orchestration", "agentic_loop"}:
            yield {"type": "error", "run_id": run_id, "message": f"Unsupported mode: {mode}"}
            return

        yield {
            "type": "run_started",
            "run_id": run_id,
            "mode": mode,
            "goal": goal,
            "agents": len(agent_specs),
            "max_rounds": max_rounds,
            "apply_changes": bool(apply_changes),
            "started_at": started_at,
        }

        final_text = ""
        steps_count = 0
        stream: AsyncGenerator[dict[str, Any], None]
        cli_cfg = cli_settings or {}
        if mode == "task_chain":
            stream = self._run_task_chain_stream(goal, agent_specs, cli_cfg)
        elif mode == "pipeline":
            stream = self._run_pipeline_stream(goal, agent_specs, cli_cfg)
        elif mode == "orchestration":
            stream = self._run_orchestration_stream(
                goal,
                agent_specs,
                cli_cfg,
                apply_changes=bool(apply_changes),
            )
        else:
            stream = self._run_agentic_loop_stream(
                goal,
                agent_specs,
                max_rounds=max_rounds,
                cli_settings=cli_cfg,
            )

        try:
            async for event in stream:
                etype = event.get("type")
                payload = dict(event)
                payload["run_id"] = run_id
                payload["emitted_at"] = datetime.now(timezone.utc).isoformat()
                if etype == "step_done":
                    steps_count += 1
                elif etype == "mode_done":
                    final_text = str(payload.get("final_output", "") or "")
                    steps_count = int(payload.get("steps_count", steps_count) or steps_count)
                    continue
                yield payload
        except Exception as e:
            logger.error("MultiOrchestrator run failed: %s", e, exc_info=True)
            yield {"type": "error", "run_id": run_id, "message": str(e)}
            return

        yield {
            "type": "run_done",
            "run_id": run_id,
            "mode": mode,
            "final_output": final_text,
            "steps_count": steps_count,
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }

    async def _run_task_chain_stream(
        self,
        goal: str,
        agents: list[AgentSpec],
        cli_settings: dict[str, Any],
    ) -> AsyncGenerator[dict[str, Any], None]:
        prev = ""
        total = len(agents)
        steps_count = 0

        for idx, agent in enumerate(agents, start=1):
            prompt = goal if not prev else (
                f"Original goal:\n{goal}\n\nPrevious agent output:\n{prev}\n\n"
                "Continue and improve the result."
            )
            yield self._make_step_started(idx, total, agent)
            output, meta = await self._execute_agent(agent, prompt, cli_settings)
            prev = output.strip() or prev
            steps_count += 1
            step = self._make_step(idx, total, agent, output, meta)
            step["type"] = "step_done"
            step["progress_pct"] = int((idx / max(total, 1)) * 100)
            yield step

        yield {"type": "mode_done", "final_output": prev, "steps_count": steps_count}

    async def _run_pipeline_stream(
        self,
        goal: str,
        agents: list[AgentSpec],
        cli_settings: dict[str, Any],
    ) -> AsyncGenerator[dict[str, Any], None]:
        stage_input = goal
        total = len(agents)
        steps_count = 0

        for idx, agent in enumerate(agents, start=1):
            prompt = (
                f"Pipeline stage {idx}/{total}\n"
                f"Goal:\n{goal}\n\n"
                f"Input from previous stage:\n{stage_input}\n\n"
                "Produce a high-quality output for the next stage."
            )
            yield self._make_step_started(idx, total, agent)
            output, meta = await self._execute_agent(agent, prompt, cli_settings)
            stage_input = output.strip() or stage_input
            steps_count += 1
            step = self._make_step(idx, total, agent, output, meta)
            step["type"] = "step_done"
            step["progress_pct"] = int((idx / max(total, 1)) * 100)
            yield step

        yield {"type": "mode_done", "final_output": stage_input, "steps_count": steps_count}

    async def _run_orchestration_stream(
        self,
        goal: str,
        agents: list[AgentSpec],
        cli_settings: dict[str, Any],
        *,
        apply_changes: bool = False,
    ) -> AsyncGenerator[dict[str, Any], None]:
        executor = self._pick_execution_agent(agents) if apply_changes else None
        analysis_agents = [a for a in agents if not executor or a.id != executor.id]
        total = len(analysis_agents) + (1 if executor else 0)
        if total <= 0:
            total = len(agents)

        pending: dict[asyncio.Task, tuple[int, AgentSpec]] = {}
        ordered_outputs: dict[int, str] = {}
        steps_count = 0

        for idx, agent in enumerate(analysis_agents, start=1):
            prompt = (
                f"Goal:\n{goal}\n\n"
                "Analyze this goal from your role perspective and return an execution-ready contribution: "
                "concrete fixes, exact files, commands, and verification steps."
            )
            yield self._make_step_started(idx, total, agent)
            task = asyncio.create_task(self._execute_agent(agent, prompt, cli_settings))
            pending[task] = (idx, agent)

        while pending:
            done_set, _ = await asyncio.wait(
                set(pending.keys()),
                return_when=asyncio.FIRST_COMPLETED,
            )
            for done in done_set:
                idx, agent = pending.pop(done)
                output, meta = await done
                ordered_outputs[idx] = output
                steps_count += 1
                step = self._make_step(idx, total, agent, output, meta)
                step["type"] = "step_done"
                step["progress_pct"] = int((steps_count / max(total, 1)) * 100)
                yield step

        assembled = []
        for idx in sorted(ordered_outputs):
            assembled.append(f"Agent {idx}:\n{ordered_outputs[idx]}")
        merged_input = "\n\n".join(assembled)
        yield {"type": "synthesis_started", "steps_count": steps_count}
        summary = await self._synthesize(goal, merged_input)
        yield {"type": "synthesis_done", "preview": summary[:280]}

        final_output = summary
        if executor:
            exec_index = steps_count + 1
            yield {
                "type": "execution_started",
                "index": exec_index,
                "total": total,
                "agent_id": executor.id,
                "agent_name": executor.name,
                "backend": executor.backend,
                "role": executor.role,
            }
            yield self._make_step_started(exec_index, total, executor)
            execution_prompt = (
                f"Goal:\n{goal}\n\n"
                f"Synthesized implementation plan:\n{summary}\n\n"
                "You are the execution agent in a real workspace. Apply the required changes directly to files, "
                "run relevant verification commands/tests, and then report exactly:\n"
                "1) files changed\n2) commands run\n3) results\n4) remaining issues."
            )
            exec_output, exec_meta = await self._execute_agent(executor, execution_prompt, cli_settings)
            steps_count += 1
            exec_step = self._make_step(exec_index, total, executor, exec_output, exec_meta)
            exec_step["type"] = "step_done"
            exec_step["progress_pct"] = int((steps_count / max(total, 1)) * 100)
            yield exec_step
            yield {
                "type": "execution_done",
                "index": exec_index,
                "total": total,
                "agent_id": executor.id,
                "agent_name": executor.name,
                "preview": (exec_output or "").strip()[:280],
            }
            final_output = (
                "Implementation Plan:\n"
                f"{summary}\n\n"
                "Execution Report:\n"
                f"{exec_output}"
            ).strip()

        yield {"type": "mode_done", "final_output": final_output, "steps_count": steps_count}

    async def _run_agentic_loop_stream(
        self,
        goal: str,
        agents: list[AgentSpec],
        *,
        max_rounds: int,
        cli_settings: dict[str, Any],
    ) -> AsyncGenerator[dict[str, Any], None]:
        planner = agents[0]
        worker = agents[1] if len(agents) > 1 else agents[0]
        critic = agents[2] if len(agents) > 2 else agents[-1]

        context = f"Goal:\n{goal}"
        step_idx = 0
        total_steps = max(1, max_rounds) * 3

        for round_num in range(1, max(1, max_rounds) + 1):
            yield {
                "type": "round_started",
                "round": round_num,
                "max_rounds": max_rounds,
                "progress_pct": int(((round_num - 1) / max(max_rounds, 1)) * 100),
            }

            plan_prompt = f"{context}\n\nRound {round_num}: create a concise next-step plan."
            step_idx += 1
            yield self._make_step_started(step_idx, total_steps, planner, round_num=round_num)
            plan_out, plan_meta = await self._execute_agent(planner, plan_prompt, cli_settings)
            plan_step = self._make_step(step_idx, total_steps, planner, plan_out, plan_meta, round_num)
            plan_step["type"] = "step_done"
            plan_step["progress_pct"] = int((step_idx / max(total_steps, 1)) * 100)
            yield plan_step

            work_prompt = (
                f"{context}\n\nPlan:\n{plan_out}\n\nExecute the plan and provide concrete output."
            )
            step_idx += 1
            yield self._make_step_started(step_idx, total_steps, worker, round_num=round_num)
            work_out, work_meta = await self._execute_agent(worker, work_prompt, cli_settings)
            work_step = self._make_step(step_idx, total_steps, worker, work_out, work_meta, round_num)
            work_step["type"] = "step_done"
            work_step["progress_pct"] = int((step_idx / max(total_steps, 1)) * 100)
            yield work_step

            review_prompt = (
                f"Goal:\n{goal}\n\nLatest output:\n{work_out}\n\n"
                "Critique the result and say if done. Start with `COMPLETE` if done, "
                "or `CONTINUE` if more iterations are needed."
            )
            step_idx += 1
            yield self._make_step_started(step_idx, total_steps, critic, round_num=round_num)
            review_out, review_meta = await self._execute_agent(critic, review_prompt, cli_settings)
            review_step = self._make_step(step_idx, total_steps, critic, review_out, review_meta, round_num)
            review_step["type"] = "step_done"
            review_step["progress_pct"] = int((step_idx / max(total_steps, 1)) * 100)
            yield review_step

            context = (
                f"Goal:\n{goal}\n\n"
                f"Plan:\n{plan_out}\n\n"
                f"Execution:\n{work_out}\n\n"
                f"Review:\n{review_out}"
            )

            complete = review_out.upper().lstrip().startswith("COMPLETE")
            yield {
                "type": "round_done",
                "round": round_num,
                "complete": complete,
                "progress_pct": int((step_idx / max(total_steps, 1)) * 100),
            }
            if complete:
                break

        yield {"type": "synthesis_started", "steps_count": step_idx}
        summary = await self._synthesize(goal, context)
        yield {"type": "synthesis_done", "preview": summary[:280]}
        yield {"type": "mode_done", "final_output": summary, "steps_count": step_idx}

    async def _run_task_chain(
        self,
        goal: str,
        agents: list[AgentSpec],
        cli_settings: dict[str, Any],
    ) -> tuple[str, list[dict[str, Any]]]:
        steps: list[dict[str, Any]] = []
        prev = ""
        for idx, agent in enumerate(agents, start=1):
            prompt = goal if not prev else (
                f"Original goal:\n{goal}\n\nPrevious agent output:\n{prev}\n\n"
                "Continue and improve the result."
            )
            output, meta = await self._execute_agent(agent, prompt, cli_settings)
            prev = output.strip() or prev
            steps.append(self._make_step(idx, len(agents), agent, output, meta))
        return prev, steps

    async def _run_pipeline(
        self,
        goal: str,
        agents: list[AgentSpec],
        cli_settings: dict[str, Any],
    ) -> tuple[str, list[dict[str, Any]]]:
        steps: list[dict[str, Any]] = []
        stage_input = goal
        total = len(agents)
        for idx, agent in enumerate(agents, start=1):
            prompt = (
                f"Pipeline stage {idx}/{total}\n"
                f"Goal:\n{goal}\n\n"
                f"Input from previous stage:\n{stage_input}\n\n"
                "Produce a high-quality output for the next stage."
            )
            output, meta = await self._execute_agent(agent, prompt, cli_settings)
            stage_input = output.strip() or stage_input
            steps.append(self._make_step(idx, total, agent, output, meta))
        return stage_input, steps

    async def _run_orchestration(
        self,
        goal: str,
        agents: list[AgentSpec],
        cli_settings: dict[str, Any],
    ) -> tuple[str, list[dict[str, Any]]]:
        steps: list[dict[str, Any]] = []
        total = len(agents)
        pending: dict[asyncio.Task, tuple[int, AgentSpec]] = {}
        for idx, agent in enumerate(agents, start=1):
            prompt = (
                f"Goal:\n{goal}\n\n"
                "Analyze this goal from your role perspective and produce your best contribution."
            )
            task = asyncio.create_task(self._execute_agent(agent, prompt, cli_settings))
            pending[task] = (idx, agent)

        ordered_outputs: dict[int, str] = {}
        while pending:
            done_set, _ = await asyncio.wait(
                set(pending.keys()),
                return_when=asyncio.FIRST_COMPLETED,
            )
            for done in done_set:
                idx, agent = pending.pop(done)
                output, meta = await done
                ordered_outputs[idx] = output
                steps.append(self._make_step(idx, total, agent, output, meta))

        assembled = []
        for idx in sorted(ordered_outputs):
            assembled.append(f"Agent {idx}:\n{ordered_outputs[idx]}")
        merged_input = "\n\n".join(assembled)
        summary = await self._synthesize(goal, merged_input)
        return summary, steps

    async def _run_agentic_loop(
        self,
        goal: str,
        agents: list[AgentSpec],
        *,
        max_rounds: int,
        cli_settings: dict[str, Any],
    ) -> tuple[str, list[dict[str, Any]]]:
        planner = agents[0]
        worker = agents[1] if len(agents) > 1 else agents[0]
        critic = agents[2] if len(agents) > 2 else agents[-1]

        steps: list[dict[str, Any]] = []
        context = f"Goal:\n{goal}"
        step_idx = 0
        for round_num in range(1, max(1, max_rounds) + 1):
            plan_prompt = (
                f"{context}\n\nRound {round_num}: create a concise next-step plan."
            )
            plan_out, plan_meta = await self._execute_agent(planner, plan_prompt, cli_settings)
            step_idx += 1
            steps.append(self._make_step(step_idx, max_rounds * 3, planner, plan_out, plan_meta, round_num))

            work_prompt = (
                f"{context}\n\nPlan:\n{plan_out}\n\nExecute the plan and provide concrete output."
            )
            work_out, work_meta = await self._execute_agent(worker, work_prompt, cli_settings)
            step_idx += 1
            steps.append(self._make_step(step_idx, max_rounds * 3, worker, work_out, work_meta, round_num))

            review_prompt = (
                f"Goal:\n{goal}\n\nLatest output:\n{work_out}\n\n"
                "Critique the result and say if done. Start with `COMPLETE` if done, "
                "or `CONTINUE` if more iterations are needed."
            )
            review_out, review_meta = await self._execute_agent(critic, review_prompt, cli_settings)
            step_idx += 1
            steps.append(self._make_step(step_idx, max_rounds * 3, critic, review_out, review_meta, round_num))

            context = (
                f"Goal:\n{goal}\n\n"
                f"Plan:\n{plan_out}\n\n"
                f"Execution:\n{work_out}\n\n"
                f"Review:\n{review_out}"
            )
            if review_out.upper().lstrip().startswith("COMPLETE"):
                break

        summary = await self._synthesize(goal, context)
        return summary, steps

    def _make_step(
        self,
        index: int,
        total: int,
        agent: AgentSpec,
        output: str,
        meta: dict[str, Any],
        round_num: int | None = None,
    ) -> dict[str, Any]:
        step = {
            "index": index,
            "total": total,
            "agent_id": agent.id,
            "agent_name": agent.name,
            "backend": agent.backend,
            "role": agent.role,
            "provider": meta.get("provider", ""),
            "model": meta.get("model", ""),
            "tools": meta.get("tools", []),
            "output": output,
            "preview": (output or "").strip()[:280],
        }
        if round_num is not None:
            step["round"] = round_num
        return step

    @staticmethod
    def _pick_execution_agent(agents: list[AgentSpec]) -> AgentSpec | None:
        for agent in agents:
            if agent.backend in {"codex_cli", "claude_code_cli"}:
                return agent
        for agent in agents:
            if agent.role == "builder":
                return agent
        return None

    def _make_step_started(
        self,
        index: int,
        total: int,
        agent: AgentSpec,
        round_num: int | None = None,
    ) -> dict[str, Any]:
        payload = {
            "type": "step_started",
            "index": index,
            "total": total,
            "agent_id": agent.id,
            "agent_name": agent.name,
            "backend": agent.backend,
            "role": agent.role,
            "progress_pct": int(((index - 1) / max(total, 1)) * 100),
        }
        if round_num is not None:
            payload["round"] = round_num
        return payload

    async def _synthesize(self, goal: str, combined: str) -> str:
        route = self.router.select_provider(TaskType.REASONING, prefer_light=False, needs_tools=False)
        if not route:
            return combined
        provider, model = route
        messages = [
            Message(
                role="system",
                content=(
                    "You are a synthesis orchestrator. Merge multi-agent outputs into one coherent final answer. "
                    "Preserve concrete details and remove duplication."
                ),
            ),
            Message(
                role="user",
                content=f"Goal:\n{goal}\n\nAgent outputs:\n{combined}\n\nReturn final merged answer.",
            ),
        ]
        result = await provider.complete(messages=messages, model=model, tools=None)
        return (result.content or combined).strip()

    async def _execute_agent(
        self,
        agent: AgentSpec,
        prompt: str,
        cli_settings: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        backend = agent.backend
        role_prompt = self._roles.get(agent.role, "")
        if agent.system_prompt:
            system_prompt = f"{role_prompt}\n\n{agent.system_prompt}".strip()
        else:
            system_prompt = role_prompt.strip()

        if backend == "provider_api":
            return await self._run_provider_agent(agent, prompt, system_prompt)
        if backend == "claude_code_cli":
            return await self._run_claude_agent(agent, prompt, system_prompt, cli_settings)
        if backend == "codex_cli":
            return await self._run_codex_agent(agent, prompt, system_prompt, cli_settings)
        raise RuntimeError(f"Unsupported backend: {backend}")

    async def _run_provider_agent(
        self,
        agent: AgentSpec,
        prompt: str,
        system_prompt: str,
    ) -> tuple[str, dict[str, Any]]:
        task_type = TaskType.CODING if self._is_coding_prompt(prompt) else TaskType.REASONING

        provider = None
        model = ""
        if agent.provider:
            provider = self.router.providers.get(agent.provider)
            if provider:
                model = agent.model or provider.get_model_for_task(task_type, light=False, max_tier=3)

        if provider is None:
            route = self.router.select_provider(task_type, prefer_light=False, needs_tools=False, max_tier=3)
            if not route:
                raise RuntimeError("No available provider for provider_api agent")
            provider, model = route

        if not model:
            model = provider.get_model_for_task(task_type, light=False, max_tier=3)
            if not model:
                raise RuntimeError(f"No model available for provider: {provider.name}")

        messages = []
        if system_prompt:
            messages.append(Message(role="system", content=system_prompt))
        messages.append(Message(role="user", content=prompt))
        result = await provider.complete(messages=messages, model=model, tools=None)
        text = (result.content or "").strip()
        return text, {"provider": provider.name, "model": model, "tools": []}

    async def _run_claude_agent(
        self,
        agent: AgentSpec,
        prompt: str,
        system_prompt: str,
        cli_settings: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        model = agent.model or str(cli_settings.get("claude_model", "")).strip()
        allowed_tools = cli_settings.get("claude_allowed_tools")
        if not isinstance(allowed_tools, list) or not allowed_tools:
            allowed_tools = ClaudeBridge.DEFAULT_TOOLS

        bridge = ClaudeBridge(
            system_prompt=system_prompt,
            model=model,
            allowed_tools=allowed_tools,
        )
        chunks: list[str] = []
        tools: list[str] = []
        done_model = model
        try:
            async for event in bridge.stream_response(prompt):
                etype = event.get("type")
                if etype == "chunk":
                    chunks.append(str(event.get("data", "")))
                elif etype == "tool":
                    tools.append(str(event.get("name", "")))
                elif etype == "done":
                    done_model = str(event.get("model", done_model or "claude"))
                elif etype == "error":
                    raise RuntimeError(str(event.get("message", "Claude CLI failed")))
        finally:
            await bridge.disconnect()

        text = "".join(chunks).strip()
        return text, {"provider": "claude-code", "model": done_model or "claude", "tools": tools}

    async def _run_codex_agent(
        self,
        agent: AgentSpec,
        prompt: str,
        system_prompt: str,
        cli_settings: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        model = agent.model or str(cli_settings.get("codex_model", "")).strip()
        sandbox = str(cli_settings.get("codex_sandbox", "workspace-write")).strip() or "workspace-write"
        approval = str(cli_settings.get("codex_approval", "never")).strip() or "never"
        working_dir = str(cli_settings.get("codex_working_dir", "")).strip()
        if not working_dir:
            try:
                working_dir = os.getcwd()
            except Exception:
                working_dir = ""

        full_prompt = prompt if not system_prompt else f"{system_prompt}\n\n{prompt}"
        bridge = CodexBridge(
            model=model,
            sandbox=sandbox,
            approval=approval,
            working_dir=working_dir,
            skip_git_repo_check=True,
        )
        chunks: list[str] = []
        tools: list[str] = []
        done_model = model
        async for event in bridge.stream_response(full_prompt):
            etype = event.get("type")
            if etype == "chunk":
                chunks.append(str(event.get("data", "")))
            elif etype == "tool":
                tools.append(str(event.get("name", "")))
            elif etype == "done":
                done_model = str(event.get("model", done_model or "default"))
            elif etype == "error":
                raise RuntimeError(str(event.get("message", "Codex CLI failed")))

        text = "\n".join([c for c in chunks if c.strip()]).strip()
        return text, {"provider": "codex-cli", "model": done_model or "default", "tools": tools}

    @staticmethod
    def _is_coding_prompt(prompt: str) -> bool:
        p = prompt.lower()
        keywords = ("code", "bug", "fix", "test", "refactor", "api", "frontend", "backend", ".py", ".js")
        return any(k in p for k in keywords)
