"""DecompositionMixin: auto_decompose, check_clarification, validate, fallback."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from core.multi_orchestrator._analysis import (
    estimate_complexity,
    has_code_keywords,
    recommend_mode,
)
from core.multi_orchestrator._types import (
    BASE_VALID_ROLES,
    DECOMPOSE_SYSTEM_TEMPLATE,
    VALID_BACKENDS,
    VALID_MODES,
    AgentSpec,
    clamp_int,
    infer_tier_from_role,
)

logger = logging.getLogger(__name__)


def _make_agent_dict(
    idx: int,
    name: str,
    backend: str,
    role: str,
    system_prompt: str,
    depends_on: list[int],
    priority: int,
    tier: int,
    provider: str = "",
    model: str = "",
) -> dict[str, Any]:
    return {
        "id": f"auto_{idx + 1}",
        "name": name,
        "backend": backend,
        "role": role,
        "provider": provider,
        "model": model,
        "system_prompt": system_prompt,
        "depends_on": depends_on,
        "priority": priority,
        "tier": tier,
    }


def _simple_agent(role: str, complexity: dict[str, Any]) -> dict[str, Any]:
    return {
        "mode": "task_chain",
        "max_rounds": 1,
        "reasoning": "Простая задача — один агент без декомпозиции",
        "agents": [
            _make_agent_dict(
                0,
                "Исполнитель",
                "provider_api",
                role,
                "",
                [],
                3,
                infer_tier_from_role(role),
            )
        ],
        "complexity": complexity,
        "auto": True,
    }


class DecompositionMixin:
    def _build_decompose_system(self) -> str:
        providers = (
            sorted(self.router.providers.keys())
            if self.router.providers
            else ["нет провайдеров"]
        )
        return DECOMPOSE_SYSTEM_TEMPLATE.format(
            providers=", ".join(providers), roles=", ".join(sorted(self._roles.keys()))
        )

    def _parse_decompose_json(
        self, text: str, goal: str, complexity: dict[str, Any]
    ) -> dict[str, Any] | None:
        m = re.search(r"\{[\s\S]*\}", text)
        if not m:
            logger.warning("_parse_decompose_json: no JSON found")
            return None
        try:
            validated = self._validate_decomposition(json.loads(m.group()), goal)
            validated["complexity"] = complexity
            return validated
        except Exception as e:
            logger.warning("_parse_decompose_json: %s", e)
            return None

    async def _decompose_with_provider(
        self,
        goal: str,
        system_prompt: str,
        user_content: str,
        complexity: dict[str, Any],
    ) -> dict[str, Any] | None:
        from providers.base import Message, TaskType

        provider_id = self._decompose_settings.get("decompose_provider", "auto")
        if provider_id == "auto":
            return None
        if self._llm_gateway is None:
            return None
        if provider_id in self.router.providers:
            prov = self.router.providers[provider_id]
            if not prov.is_available():
                return None
            model = prov.get_model_for_task(
                TaskType.REASONING, light=False, max_tier=1
            ) or prov.get_model_for_task(TaskType.REASONING, light=True, max_tier=3)
            if not model:
                return None
            result, _, _ = await self._llm_gateway.complete(
                [
                    Message(role="system", content=system_prompt),
                    Message(role="user", content=user_content),
                ],
                TaskType.REASONING,
                provider=prov,
                model=model,
                prefer_light=False,
                max_tier=1,
                purpose="multi_orchestrator_decompose_selected",
            )
            if result is None:
                return None
            return self._parse_decompose_json(
                (result.content or "").strip(), goal, complexity
            )
        if provider_id in ("claude_code_cli", "codex_cli", "cursor_cli", "copilot_cli"):
            return await self._decompose_with_cli(
                provider_id, system_prompt, user_content, goal, complexity
            )
        logger.warning("Unknown decompose provider '%s', fallback to auto", provider_id)
        return None

    async def _decompose_with_cli(
        self,
        backend: str,
        system_prompt: str,
        user_content: str,
        goal: str,
        complexity: dict[str, Any],
    ) -> dict[str, Any] | None:
        combined = f"{system_prompt}\n\n{user_content}"
        try:
            chunks: list[str] = []
            if backend == "claude_code_cli":
                from core.claude_bridge import ClaudeBridge

                bridge = ClaudeBridge(system_prompt=system_prompt)
                async for ev in bridge.stream_response(user_content):
                    if ev.get("type") == "chunk":
                        chunks.append(str(ev.get("data", "")))
                try:
                    await bridge.disconnect()
                except Exception:
                    pass
            elif backend == "codex_cli":
                from core.codex_bridge import CodexBridge

                bridge = CodexBridge()
                async for ev in bridge.stream_response(combined):
                    if ev.get("type") == "chunk":
                        chunks.append(str(ev.get("data", "")))
            elif backend == "cursor_cli":
                from core.cursor_bridge import CursorBridge

                bridge = CursorBridge()
                async for ev in bridge.stream_response(combined):
                    if ev.get("type") == "chunk":
                        chunks.append(str(ev.get("data", "")))
            elif backend == "copilot_cli":
                from core.copilot_bridge import CopilotBridge

                bridge = CopilotBridge()
                async for ev in bridge.stream_response(combined):
                    if ev.get("type") == "chunk":
                        chunks.append(str(ev.get("data", "")))
            else:
                return None
            text = "".join(chunks).strip()
            return self._parse_decompose_json(text, goal, complexity) if text else None
        except Exception as e:
            logger.error("CLI decompose via %s failed: %s", backend, e, exc_info=True)
            return None

    async def check_clarification(
        self, goal: str, user_answers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        no_clarify = {
            "needs_clarification": False,
            "questions": [],
            "proceed": True,
            "enriched_goal": goal,
        }
        if not goal.strip() or not self._decompose_settings.get("ask_questions", True):
            return no_clarify
        from providers.base import Message, TaskType

        route = self.router.select_provider(
            TaskType.CHAT, prefer_light=False, needs_tools=False
        )
        if not route or self._llm_gateway is None:
            return no_clarify
        provider, model = route
        enriched_goal = goal
        if user_answers and any(user_answers.values()):
            answers_section = (
                "\n\nUSER'S CLARIFICATIONS (incorporate into decomposition context):\n"
            )
            answers_section += "".join(
                f"- {qid}: {ans}\n" for qid, ans in user_answers.items() if ans.strip()
            )
            enriched_goal = goal + answers_section
        prompt = (
            "You are an expert AI orchestration analyst. Analyze the user's goal and determine "
            "if critical clarifications are needed BEFORE decomposing into a multi-agent workflow.\n\n"
            "Focus on ambiguities that would affect agent selection, decomposition strategy, or constraints:\n"
            "- Unclear scope (what's in/out?)\n- Missing success criteria\n- Conflicting requirements\n"
            "- Resource/environment assumptions\n- Output format\n\n"
            f"GOAL: {enriched_goal}\n\n"
            "Return JSON only — no markdown fences, no extra text:\n"
            '{"needs_clarification": <true|false>, "questions": [{"id":"<q_id>", "text":"<specific question>"}], "proceed": <true|false>, "rationale": "<brief explanation>"}\n\n'
            "Rules:\n- needs_clarification=true ONLY if missing info would cause wrong decomposition\n"
            "- proceed=true if the goal is clear enough\n- Max 3 SHORT questions\n"
            "- If proceed=true, set needs_clarification=false and questions=[]"
        )
        try:
            result, _, _ = await self._llm_gateway.complete(
                [Message(role="user", content=prompt)],
                TaskType.CHAT,
                provider=provider,
                model=model,
                prefer_light=False,
                purpose="multi_orchestrator_clarify",
            )
            if result is None:
                return {**no_clarify, "enriched_goal": enriched_goal}
            text = (result.content or "").strip()
            m = re.search(r"\{[\s\S]*\}", text)
            if not m:
                return {**no_clarify, "enriched_goal": enriched_goal}
            parsed = json.loads(m.group())
            questions = parsed.get("questions") or []
            return {
                "needs_clarification": bool(parsed.get("needs_clarification", False)),
                "questions": [
                    {"id": q.get("id", f"q{i}"), "text": str(q.get("text", ""))}
                    for i, q in enumerate(questions[:3])
                ],
                "proceed": bool(parsed.get("proceed", True)),
                "enriched_goal": enriched_goal,
                "rationale": str(parsed.get("rationale", "")),
            }
        except Exception as e:
            logger.warning("check_clarification failed: %s", e)
            return {**no_clarify, "enriched_goal": enriched_goal}

    async def auto_decompose(self, goal: str) -> dict[str, Any]:
        if not goal.strip() or not self._decompose_settings.get("enabled", True):
            return self._fallback_decompose(goal)
        complexity = estimate_complexity(goal)
        threshold = self._decompose_settings.get("simple_threshold", 3)
        if complexity["score"] <= threshold:
            role = "builder" if has_code_keywords(goal.lower()) else "analyst"
            return _simple_agent(role, complexity)
        system_prompt = self._build_decompose_system()
        user_content = (
            f"Analyze this goal and create the optimal multi-agent execution plan.\n\n"
            f"GOAL:\n{goal}\n\nComplexity analysis: score={complexity['score']}/10, "
            f"factors={', '.join(complexity['factors']) or 'none'}, "
            f"domains={', '.join(complexity['domains']) or 'general'}, "
            f"suggested agents: {complexity['suggested_agents']}\n\nReturn JSON only."
        )
        try:
            selected = await self._decompose_with_provider(
                goal, system_prompt, user_content, complexity
            )
            if selected is not None:
                return selected
        except Exception as e:
            logger.warning("Selected decompose provider failed: %s", e)
        from providers.base import Message, TaskType

        route = self.router.select_provider(
            TaskType.REASONING, prefer_light=False, needs_tools=False
        )
        if not route or self._llm_gateway is None:
            return self._fallback_decompose(goal)
        provider, model = route
        try:
            result, _, _ = await self._llm_gateway.complete(
                [
                    Message(role="system", content=system_prompt),
                    Message(role="user", content=user_content),
                ],
                TaskType.REASONING,
                provider=provider,
                model=model,
                prefer_light=False,
                max_tier=1,
                purpose="multi_orchestrator_decompose_auto",
            )
            if result is None:
                return self._fallback_decompose(goal)
            parsed = self._parse_decompose_json(
                (result.content or "").strip(), goal, complexity
            )
            return parsed if parsed is not None else self._fallback_decompose(goal)
        except Exception as e:
            logger.error("auto_decompose LLM failed: %s", e, exc_info=True)
            return self._fallback_decompose(goal)

    def _validate_decomposition(
        self, data: dict[str, Any], goal: str
    ) -> dict[str, Any]:
        valid_roles = set(self._roles.keys()) | BASE_VALID_ROLES
        available_providers = (
            set(self.router.providers.keys()) if self.router.providers else set()
        )
        mode = str(data.get("mode", "task_chain")).strip()
        if mode not in VALID_MODES:
            mode = "task_chain"
        max_rounds = clamp_int(data.get("max_rounds", 3), 1, 10, 3)
        llm_complexity = clamp_int(data.get("complexity", 0), 0, 10, 0)
        reasoning = str(data.get("reasoning", "Автоматическая декомпозиция")).strip()
        raw_agents = data.get("agents", [])
        if not isinstance(raw_agents, list) or not raw_agents:
            return self._fallback_decompose(goal)
        max_agents = self._decompose_settings.get("max_agents", 4)
        agents: list[dict[str, Any]] = []
        for i, raw in enumerate(raw_agents[:max_agents]):
            if not isinstance(raw, dict):
                continue
            name = str(raw.get("name", f"Агент {i + 1}")).strip() or f"Агент {i + 1}"
            backend = str(raw.get("backend", "provider_api")).strip()
            if backend not in VALID_BACKENDS:
                backend = "provider_api"
            role = str(raw.get("role", "analyst")).strip()
            if role not in valid_roles:
                role = "analyst"
            provider = str(raw.get("provider", "")).strip()
            if provider and provider not in available_providers:
                provider = ""
            deps = raw.get("depends_on", [])
            deps = [
                int(d)
                for d in (deps if isinstance(deps, list) else [])
                if isinstance(d, (int, float))
                and 0 <= int(d) < min(len(raw_agents), max_agents)
            ]
            tier = clamp_int(raw.get("tier"), 1, 3, None)
            if tier is None:
                tier = infer_tier_from_role(role)
            agents.append(
                _make_agent_dict(
                    i,
                    name,
                    backend,
                    role,
                    str(raw.get("system_prompt", "")).strip(),
                    deps,
                    clamp_int(raw.get("priority", 3), 1, 5, 3),
                    tier,
                    provider,
                    str(raw.get("model", "")).strip(),
                )
            )
        if not agents:
            return self._fallback_decompose(goal)
        # Agentic loop: ensure exactly 3 agents
        if mode == "agentic_loop":
            _defaults = [
                (
                    "Планировщик",
                    "planner",
                    "Создай детальный план действий для достижения цели.",
                    1,
                ),
                (
                    "Исполнитель",
                    "builder",
                    "Реализуй план и предоставь конкретный результат.",
                    1,
                ),
                (
                    "Критик",
                    "critic",
                    "Оцени качество результата и укажи что нужно доработать.",
                    2,
                ),
            ]
            while len(agents) < 3:
                idx = len(agents)
                n, r, sp, t = _defaults[idx]
                agents.append(
                    _make_agent_dict(
                        idx,
                        n,
                        "provider_api",
                        r,
                        sp,
                        [idx - 1] if idx > 0 else [],
                        3,
                        t,
                    )
                )
            if len(agents) > 3:
                agents = agents[:3]
        if mode != "agentic_loop" and llm_complexity <= 3 and len(agents) > 2:
            agents = agents[:1]
        count = len(agents)
        for a in agents:
            a["depends_on"] = [d for d in a.get("depends_on", []) if 0 <= d < count]
        return {
            "mode": mode,
            "max_rounds": max_rounds,
            "reasoning": reasoning,
            "agents": agents,
            "llm_complexity": llm_complexity,
            "auto": True,
        }

    def _fallback_decompose(self, goal: str) -> dict[str, Any]:
        rec = recommend_mode(goal)
        mode = rec["mode"]
        complexity = estimate_complexity(goal)
        reasoning = f"Автоподбор по ключевым словам: {rec['reason']}"
        text = goal.lower()
        if complexity["score"] <= 3:
            role = "builder" if has_code_keywords(text) else "analyst"
            return _simple_agent(role, complexity)
        has_code = has_code_keywords(text)
        has_analysis = any(
            k in text
            for k in (
                "анализ",
                "исследуй",
                "research",
                "analyze",
                "review",
                "проверь",
                "аудит",
                "audit",
                "найди",
                "search",
            )
        )
        has_design = any(
            k in text
            for k in ("спроектируй", "архитектур", "design", "plan", "структур")
        )
        has_testing = any(
            k in text for k in ("тест", "test", "coverage", "e2e", "проверь работу")
        )
        has_docs = any(
            k in text for k in ("документ", "readme", "doc", "описание", "комментари")
        )
        if mode == "agentic_loop":
            return {
                "mode": mode,
                "max_rounds": 3,
                "reasoning": reasoning,
                "agents": [
                    _make_agent_dict(
                        0,
                        "Планировщик",
                        "provider_api",
                        "planner",
                        "Создай детальный план выполнения задачи.",
                        [],
                        5,
                        1,
                    ),
                    _make_agent_dict(
                        1,
                        "Исполнитель",
                        "provider_api",
                        "builder",
                        "Выполни план и предоставь конкретный результат.",
                        [0],
                        4,
                        1,
                    ),
                    _make_agent_dict(
                        2,
                        "Критик",
                        "provider_api",
                        "critic",
                        "Проверь результат на качество, ошибки и полноту.",
                        [1],
                        4,
                        2,
                    ),
                ],
                "complexity": complexity,
                "auto": True,
            }
        agents: list[dict[str, Any]] = []
        dep = -1
        _aspects = [
            (
                has_analysis,
                "Аналитик",
                "analyst",
                "Проведи глубокий анализ задачи, выяви риски и ограничения.",
                5,
                2,
                "provider_api",
            ),
            (
                has_design,
                "Архитектор",
                "architect",
                "Спроектируй решение, определи структуру и интерфейсы.",
                4,
                1,
                "provider_api",
            ),
            (
                has_code,
                "Разработчик",
                "builder",
                "Реализуй конкретный код и изменения в файлах.",
                4,
                1,
                "claude_code_cli",
            ),
            (
                has_testing,
                "Тестировщик",
                "validator",
                "Проверь корректность результата, запусти тесты.",
                3,
                2,
                "claude_code_cli" if has_code else "provider_api",
            ),
            (
                has_docs,
                "Документатор",
                "summarizer",
                "Составь документацию и описание результатов.",
                2,
                3,
                "provider_api",
            ),
        ]
        for flag, name, role, sp, prio, tier, be in _aspects:
            if flag:
                agents.append(
                    _make_agent_dict(
                        len(agents),
                        name,
                        be,
                        role,
                        sp,
                        [dep] if dep >= 0 else [],
                        prio,
                        tier,
                    )
                )
                dep = len(agents) - 1
        if complexity["score"] >= 5:
            agents.append(
                _make_agent_dict(
                    len(agents),
                    "Ревьюер",
                    "provider_api",
                    "reviewer",
                    "Проверь результат на ошибки, качество и полноту.",
                    [dep] if dep >= 0 else [],
                    3,
                    2,
                )
            )
        if len(agents) < 2:
            agents.insert(
                0,
                _make_agent_dict(
                    0,
                    "Исследователь",
                    "provider_api",
                    "researcher",
                    "Изучи задачу и собери необходимую информацию.",
                    [],
                    5,
                    3,
                ),
            )
            for a in agents[1:]:
                a["depends_on"] = [d + 1 for d in a.get("depends_on", [])]
        return {
            "mode": mode,
            "max_rounds": 3,
            "reasoning": reasoning,
            "agents": agents,
            "complexity": complexity,
            "auto": True,
        }
