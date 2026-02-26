import asyncio
import json
import logging
import time
from typing import AsyncGenerator, Callable, Optional
from providers.base import TaskType, CompletionResult
from core.router import ProviderRouter, COOLDOWN_TPM, COOLDOWN_RATE_LIMIT, COOLDOWN_ERROR
from core.context import ConversationContext
from tools.registry import ToolRegistry
from memory.manager import MemoryManager
from core.skills import SkillRouter
from core.planner import AgentPlanner
from core.subagent import SubAgentCoordinator, ResultAggregator
from utils.translator import Translator

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 10
MAX_AUTO_CONTINUES = 2
TOOL_TIMEOUT = 30
MAX_SELF_CORRECTIONS = 3
MAX_TOOL_RETRIES = 2

# Special marker for tool call indication (Unicode PUA delimited — safe for Telegram/logging/SQLite)
TOOL_MARKER = "\ue000TOOL:{name}\ue000"

_AUTO_CONTINUE_PHRASES = [
    "понял", "хорошо", "окей", "конечно", "сейчас",
    "приступаю", "начинаю", "выполняю", "давай", "давайте",
    "напишу", "создам", "сделаю", "реализую", "подготовлю",
    "могу помочь", "помогу", "разберу", "попробую",
    "understood", "sure", "of course", "alright",
    "i'll", "i will", "let me", "starting", "proceeding",
]

_PLAN_MARKERS = [
    "план:", "шаги:", "steps:", "plan:", "1.", "1)", "- [",
    "во-первых", "первым делом", "сначала", "для начала",
    "для этого", "нужно будет", "потребуется",
]


def _is_valid_tool_args(args: dict) -> bool:
    """Return False if any string value contains corrupted Unicode (control chars, PUA, null bytes)."""
    def check_str(s: str) -> bool:
        if "\x00" in s:
            return False
        bad = sum(
            1 for c in s
            if (ord(c) <= 0x1F or 0x7F <= ord(c) <= 0x9F or (0xE001 <= ord(c) <= 0xF8FF))
        )
        return bad / max(len(s), 1) <= 0.2

    def check_value(v) -> bool:
        if isinstance(v, str):
            return check_str(v)
        if isinstance(v, dict):
            return all(check_value(x) for x in v.values())
        if isinstance(v, list):
            return all(check_value(x) for x in v)
        return True

    return all(check_value(v) for v in args.values())


def _estimate_tokens(messages_str_len: int, tools_schema_count: int) -> int:
    """Rough token estimate for TPM budget checks.

    ~4 chars per token for messages, ~150 tokens per tool schema.
    """
    return messages_str_len // 4 + tools_schema_count * 150


class Orchestrator:
    """Main brain - runs the agent loop: LLM -> tool calls -> LLM -> ... -> final response."""

    def __init__(
        self,
        router: ProviderRouter,
        tool_registry: ToolRegistry,
        memory_manager: MemoryManager,
        context: Optional[ConversationContext] = None,
        skill_router: "SkillRouter | None" = None,
        translator: "Translator | None" = None,
    ):
        self.router = router
        self.tools = tool_registry
        self.memory = memory_manager
        self.context = context or ConversationContext()
        self._lock = asyncio.Lock()
        self.skill_router = skill_router
        self.translator = translator
        self._planner = AgentPlanner()
        self._total_input_tokens = 0
        self._total_output_tokens = 0
        self._total_requests = 0
        self._total_subagent_tokens = 0
        self._providers_used: set[str] = set()
        self._error_tracker: dict[str, int] = {}
        self._correction_count = 0

    def get_session_stats(self) -> dict:
        return {
            "input_tokens": self._total_input_tokens,
            "output_tokens": self._total_output_tokens,
            "total_tokens": self._total_input_tokens + self._total_output_tokens,
            "requests": self._total_requests,
            "providers_used": list(self._providers_used),
            "subagent_tokens": self._total_subagent_tokens,
        }

    async def _try_skill_shortcut(self, content: str | list) -> str | None:
        """Try to handle message via skill shortcut (0 LLM tokens)."""
        if not self.skill_router or not isinstance(content, str):
            return None
        match = self.skill_router.try_match(content)
        if match is None or match.confidence < 0.8:
            return None
        try:
            return await self.skill_router.execute(match)
        except Exception as e:
            logger.warning(f"Skill {match.skill_name} failed: {e}, falling back to agent")
            return None

    def _detect_task_type(self, content: str | list) -> TaskType:
        """Detect task type from user message content."""
        if isinstance(content, list):
            return TaskType.VISION
        text = content.lower()
        code_words = ["code", "script", "function", "program", "debug", "fix", "код", "скрипт", "программ", "баг", "функци", "implement", "refactor", "api", "endpoint", "класс", "модуль", "метод", "алгоритм"]
        if any(kw in text for kw in code_words):
            return TaskType.CODING
        if any(kw in text for kw in ["напиши", "реализуй", "создай"]):
            code_context = ["скрипт", "код", "функци", "програм", "класс", "модуль", "бот", "сервер", "api", "парсер", "script", "code", "bot", "parser", "crawler", "сервис", "утилит", "тул", "tool"]
            if any(ctx in text for ctx in code_context):
                return TaskType.CODING
        if any(kw in text for kw in ["think", "analyze", "reason", "explain why", "compare", "подумай", "объясни почему", "проанализируй", "сравни", "разбери"]):
            return TaskType.REASONING
        return TaskType.CHAT

    def _is_simple_task(self, content: str | list, task_type: TaskType | None = None) -> bool:
        """Detect if task is simple enough for a light model."""
        if isinstance(content, list):
            return False
        if task_type is None:
            task_type = self._detect_task_type(content)
        if task_type in (TaskType.CODING, TaskType.REASONING):
            return False
        text = content.strip().lower()
        if len(text) < 50:
            return True
        simple_triggers = [
            "открой", "закрой", "запусти", "выключи", "включи",
            "какая погода", "погода в", "курс", "сколько стоит",
            "новости", "напомни", "поставь напоминание",
            "создай заметку", "список заметок", "список задач",
            "скриншот", "громкость", "статус", "время", "дата",
            "open", "close", "launch", "weather", "volume",
            "screenshot", "status",
        ]
        return any(trigger in text for trigger in simple_triggers)

    def _select_tools_schema(self, user_text: str, is_simple: bool) -> list[dict]:
        """Select tool schema based on task complexity."""
        return self.tools.get_openai_schema(user_message=user_text)

    def _is_intermediate_response(self, content: str, task_type: TaskType, tools_available: bool) -> bool:
        """Return True if the LLM response looks like an acknowledgment that should trigger auto-continue."""
        if task_type not in (TaskType.CODING, TaskType.REASONING):
            return False
        if not tools_available:
            return False
        if not content or not content.strip():
            return False
        text = content.strip().lower()
        if len(text) > 600:
            return False
        if "```" in content:
            return False
        if len(text) < 500 and any(p in text for p in _AUTO_CONTINUE_PHRASES):
            return True
        if any(marker in text for marker in _PLAN_MARKERS):
            if "def " not in text and "import " not in text and "class " not in text:
                return True
        return False

    def _classify_and_set_cooldown(self, provider_name: str, error: Exception) -> None:
        """Classify 429 error type and set appropriate cooldown."""
        error_str = str(error).lower()
        is_rate_limit = (
            "429" in error_str
            or "rate_limit" in error_str
            or type(error).__name__ in ("RateLimitError", "HTTPStatusError")
        )
        if is_rate_limit:
            is_tpm = "tokens" in error_str and ("per minute" in error_str or "tpm" in error_str)
            cooldown = COOLDOWN_TPM if is_tpm else COOLDOWN_RATE_LIMIT
            logger.warning(f"Rate limited by {provider_name} ({'TPM' if is_tpm else 'RPM/RPD'}), cooldown {cooldown}s")
            self.router.set_cooldown(provider_name, cooldown)
        else:
            logger.error(f"Provider {provider_name} failed: {error}")
            self.router.report_failure(provider_name)

    async def _get_completion(self, provider, model, messages, tools_schema, task_type, prefer_light=False, max_tier: int = 3):
        """Single completion attempt with one fallback on provider failure."""
        needs_tools = bool(tools_schema)
        try:
            t0 = time.monotonic()
            result = await provider.complete(
                messages=messages,
                model=model,
                tools=tools_schema if tools_schema else None,
            )
            elapsed = time.monotonic() - t0
            self.router.report_success(provider.name)
            self.router.report_latency(provider.name, elapsed)
            self._total_input_tokens += result.input_tokens
            self._total_output_tokens += result.output_tokens
            self._total_requests += 1
            self._providers_used.add(result.provider or provider.name)
            return result, provider, model
        except Exception as e:
            self._classify_and_set_cooldown(provider.name, e)
            route = self.router.select_provider(task_type, prefer_light=prefer_light, needs_tools=needs_tools, max_tier=max_tier)
            if not route:
                return None, None, None
            fallback_provider, fallback_model = route
            logger.info(f"Falling back to {fallback_provider.name}/{fallback_model}")
            t0 = time.monotonic()
            result = await fallback_provider.complete(
                messages=messages,
                model=fallback_model,
                tools=tools_schema if tools_schema else None,
            )
            elapsed = time.monotonic() - t0
            self.router.report_success(fallback_provider.name)
            self.router.report_latency(fallback_provider.name, elapsed)
            self._total_input_tokens += result.input_tokens
            self._total_output_tokens += result.output_tokens
            self._total_requests += 1
            self._providers_used.add(result.provider or fallback_provider.name)
            return result, fallback_provider, fallback_model

    def _build_task_brief(self, content: str | list, task_type: TaskType, tool_calls_log: list[str]) -> str:
        text = content if isinstance(content, str) else "multimodal message"
        brief = f"Task: {text[:150]}\nType: {task_type.value}"
        if tool_calls_log:
            brief += f"\nTools used: {', '.join(tool_calls_log[-5:])}"
        return brief

    def _maybe_reroute(self, provider, task_type, prefer_light, tools_schema, max_tier: int = 3):
        """Check if current provider still has TPM budget; re-route if not."""
        estimated = _estimate_tokens(0, len(tools_schema)) + 1500
        if provider.has_tpm_budget(estimated):
            return None
        logger.info(f"Provider {provider.name} low on TPM, attempting re-route")
        return self.router.select_provider(
            task_type, prefer_light=prefer_light, estimated_tokens=estimated, needs_tools=bool(tools_schema), max_tier=max_tier
        )

    async def _execute_tool_calls(self, tool_calls: list, tool_calls_log: list[str]) -> None:
        """Parse, validate, and execute tool calls in parallel with timeout."""
        valid_calls: list[tuple[str, str, dict]] = []
        for tc in tool_calls:
            func_name = tc["function"]["name"]
            try:
                args = json.loads(tc["function"]["arguments"])
            except (json.JSONDecodeError, TypeError):
                args = {}
            if not isinstance(args, dict):
                args = {}

            if not _is_valid_tool_args(args):
                logger.warning(f"Rejected corrupted tool call: {func_name}")
                self.context.add_tool_result(tc["id"], "Error: corrupted arguments, please retry with valid text")
                continue

            valid_calls.append((tc["id"], func_name, args))

        if not valid_calls:
            return

        async def _run_one(tool_id: str, func_name: str, args: dict) -> tuple[str, str, dict, str]:
            logger.info(f"Tool call: {func_name}({args})")
            try:
                result = await asyncio.wait_for(
                    self.tools.execute(func_name, args), timeout=TOOL_TIMEOUT
                )
            except asyncio.TimeoutError:
                logger.warning(f"Tool {func_name} timed out after {TOOL_TIMEOUT}s")
                result = f"Error: tool {func_name} timed out after {TOOL_TIMEOUT}s"
            except Exception as e:
                logger.error(f"Tool {func_name} failed: {e}")
                result = f"Error executing {func_name}: {e}"
            return tool_id, func_name, args, str(result)

        tasks = [_run_one(tid, fn, a) for tid, fn, a in valid_calls]
        results = await asyncio.gather(*tasks)

        for tool_id, func_name, args, tool_result in results:
            self.context.add_tool_result(tool_id, tool_result)
            tool_calls_log.append(f"{func_name}({list(args.keys())})")

    def _check_tool_errors(self, tool_calls_log: list[str]) -> str | None:
        """Check recent tool results for errors, return correction hint if needed."""
        if self._correction_count >= MAX_SELF_CORRECTIONS:
            return None

        recent_tools = [m for m in self.context.messages[-10:] if m.role == "tool"]
        errors = []
        for m in recent_tools:
            content = m.content if isinstance(m.content, str) else str(m.content)
            if content.startswith("Error:") or content.startswith("Error executing"):
                errors.append(content)
                # Extract tool name from error message
                if content.startswith("Error executing "):
                    tn = content.split("Error executing ")[1].split(":")[0]
                    self._error_tracker[tn] = self._error_tracker.get(tn, 0) + 1
                elif content.startswith("Error: tool ") and "timed out" in content:
                    tn = content.split("Error: tool ")[1].split(" ")[0]
                    self._error_tracker[tn] = self._error_tracker.get(tn, 0) + 1

        if not errors:
            self._error_tracker.clear()
            return None

        self._correction_count += 1

        repeated_failures = [
            tn for tn, count in self._error_tracker.items()
            if count >= MAX_TOOL_RETRIES
        ]

        hint_parts = ["[Self-correction] Previous tool call(s) returned errors:"]
        for err in errors[:3]:
            hint_parts.append(f"- {err[:200]}")

        hint_parts.append("\nAnalyze what went wrong. Consider:")
        hint_parts.append("- Are the arguments correct? (types, paths, values)")
        hint_parts.append("- Is there an alternative approach to achieve the same goal?")
        hint_parts.append("- Can you use a different tool instead?")

        if repeated_failures:
            hint_parts.append(f"\nTools failing repeatedly: {', '.join(set(repeated_failures))}. Try a DIFFERENT approach — do NOT retry these with the same strategy.")

        return "\n".join(hint_parts)

    async def _agent_loop(
        self,
        content: str | list,
        force_light: bool | None = None,
        cancel_check: Callable[[], bool] | None = None,
        streaming: bool = False,
    ) -> AsyncGenerator[tuple[str, str], None]:
        """Core agent loop. Yields (event_type, data) tuples.

        Event types:
        - "skill": skill shortcut result
        - "tool": tool name (for UI markers, streaming only)
        - "text": complete response text
        - "chunk": streaming text chunk
        - "error": error message
        """
        self._error_tracker.clear()
        self._correction_count = 0

        # --- Setup: translate, skill check, context ---
        context_content = content
        if self.translator and isinstance(content, str):
            context_content, _ = await self.translator.to_english(content)

        skill_result = await self._try_skill_shortcut(content)
        if skill_result is not None:
            self.context.add_message("user", context_content)
            self.context.add_message("assistant", skill_result)
            query = content if isinstance(content, str) else "skill"
            await self.memory.auto_save(query, skill_result)
            yield ("skill", skill_result)
            return

        self.context.add_message("user", context_content)

        query = content if isinstance(content, str) else "multimodal message"
        memory_context = await self.memory.get_relevant_context(query)

        task_type = self._detect_task_type(content)
        prefer_light = self._is_simple_task(content, task_type)
        if force_light is not None:
            prefer_light = force_light

        user_text = content if isinstance(content, str) else ""
        tools_schema = self._select_tools_schema(user_text, prefer_light)

        if prefer_light and task_type == TaskType.CHAT:
            tools_schema = []

        # --- Provider selection ---
        estimated = _estimate_tokens(len(str(context_content)), len(tools_schema)) + 1500
        route = self.router.select_provider(
            task_type, prefer_light=prefer_light, estimated_tokens=estimated,
            needs_tools=bool(tools_schema),
        )
        if not route:
            route = self.router.select_provider(task_type, prefer_light=True, estimated_tokens=estimated)
            if not route:
                yield ("error", "All AI providers are currently unavailable. Please try again later.")
                return
            tools_schema = []
            logger.warning("No tool-capable provider available, falling back to no-tools mode")

        provider, model = route

        # --- Planning: detect complex task, generate plan ---
        plan = None
        if self._planner.should_plan(user_text, task_type) and tools_schema:
            tools_names = [t["function"]["name"] for t in tools_schema]
            try:
                plan = await self._planner.create_plan(user_text, provider, model, tools_names)
            except Exception as e:
                logger.warning(f"Plan generation failed: {e}")
            if plan:
                yield ("plan", json.dumps(plan.to_dict()))
                self.context.plan_context = plan.get_context_string()

        # --- Parallel execution: detect and run independent sub-tasks ---
        if (
            not plan
            and tools_schema
            and self._planner.should_parallelize(user_text, task_type)
        ):
            try:
                from config import settings
                if settings.subagent_enabled:
                    parallel_plan = await self._planner.create_parallel_plan(
                        user_text, provider, model,
                        [t["function"]["name"] for t in tools_schema],
                    )
                    if parallel_plan and parallel_plan.has_parallelism:
                        async for event_type, data in self._run_parallel(
                            content, parallel_plan, provider, model, memory_context,
                            cancel_check, streaming,
                        ):
                            yield (event_type, data)
                        return
            except Exception as e:
                logger.warning(f"Parallel execution setup failed, falling back to sequential: {e}")

        had_tool_calls = False
        auto_continues = 0
        tool_calls_log: list[str] = []
        model_tiers = getattr(provider, 'model_tiers', {})
        original_tier = model_tiers.get(model, 2)

        # --- Agent loop ---
        plan_extra = len(plan.steps) * 3 if plan else 0
        max_rounds = min(MAX_TOOL_ROUNDS + plan_extra, 30)
        for round_num in range(max_rounds):
            if cancel_check and cancel_check():
                self.context.task_brief = ""
                self.context.plan_context = ""
                return

            if round_num > 0:
                new_route = self._maybe_reroute(provider, task_type, prefer_light, tools_schema, max_tier=original_tier)
                if new_route:
                    provider, model = new_route
                    self.context.task_brief = self._build_task_brief(content, task_type, tool_calls_log)
                    logger.info(f"Re-routed to {provider.name}/{model} mid-loop (round {round_num}), task_brief set")

            messages = self.context.get_messages(memory_context)

            try:
                result, provider, model = await self._get_completion(
                    provider, model, messages, tools_schema, task_type, prefer_light,
                    max_tier=original_tier,
                )
            except Exception as e:
                yield ("error", f"Error: {e}")
                return

            if result is None:
                tool_msgs = [m for m in self.context.messages[-10:] if m.role == "tool"]
                if tool_msgs:
                    partial = "Providers temporarily unavailable. Partial results:\n"
                    for m in tool_msgs:
                        content_str = m.content if isinstance(m.content, str) else str(m.content)
                        partial += f"- {content_str[:200]}\n"
                    yield ("error", partial)
                else:
                    yield ("error", "All AI providers temporarily unavailable. Try again in a minute.")
                return

            logger.info(f"LLM response: {result.provider}/{result.model}, content={len(result.content)}ch, tools={len(result.tool_calls)}")

            if not result.tool_calls:
                # Plan step advancement
                if plan and plan.current_step and plan.current_step.status == "in_progress":
                    plan.mark_current_complete(result.content[:200] if result.content else "")
                    next_step = plan.advance()
                    if next_step:
                        yield ("plan_step", json.dumps(plan.to_dict()))
                        self.context.plan_context = plan.get_context_string()
                        self.context.add_message("assistant", result.content or "Done.")
                        step_msg = f"Step done. Now execute step {next_step.id}: {next_step.description}"
                        if next_step.tools_hint:
                            step_msg += f"\nUse tools: {', '.join(next_step.tools_hint)}"
                        self.context.add_message("user", step_msg)
                        auto_continues = 0
                        had_tool_calls = False
                        if streaming:
                            yield ("chunk", result.content or "")
                        continue
                    else:
                        plan.status = "completed"
                        yield ("plan_complete", json.dumps(plan.to_dict()))
                        self.context.plan_context = ""

                # Auto-continue for intermediate acknowledgments
                if (auto_continues < MAX_AUTO_CONTINUES
                        and self._is_intermediate_response(result.content, task_type, bool(tools_schema))):
                    logger.info(f"Auto-continuing (round {round_num}): {result.content[:80]!r}")
                    self.context.add_message("assistant", result.content)
                    self.context.add_message("user", "Continue. Execute the task using available tools.")
                    auto_continues += 1
                    if streaming:
                        yield ("tool", "auto_continue")
                    continue

                # Final response — stream if applicable
                if streaming and had_tool_calls and provider.supports_streaming:
                    accumulated = []
                    try:
                        stream_messages = self.context.get_messages(memory_context)
                        async for chunk in provider.stream(stream_messages, model):
                            if cancel_check and cancel_check():
                                full_response = "".join(accumulated)
                                if full_response:
                                    self.context.add_message("assistant", full_response)
                                self.context.task_brief = ""
                                return
                            accumulated.append(chunk)
                            yield ("chunk", chunk)
                        full_response = "".join(accumulated)
                    except Exception as e:
                        logger.error(f"Streaming failed for {provider.name}: {e}")
                        full_response = "".join(accumulated)
                        if not full_response:
                            yield ("text", result.content)
                            full_response = result.content
                else:
                    yield ("text", result.content)
                    full_response = result.content

                self.context.add_message("assistant", full_response)
                self.context.task_brief = ""
                self.context.plan_context = ""
                await self.context.maybe_summarize()
                await self.memory.auto_save(query, full_response)
                stats = self.get_session_stats()
                logger.info(f"Session: {stats['total_tokens']} tokens across {stats['requests']} requests")
                return

            # --- Tool calls: yield markers then execute in parallel ---
            had_tool_calls = True
            self.context.add_assistant_tool_calls(result.content, result.tool_calls)

            if streaming:
                for tc in result.tool_calls:
                    yield ("tool", tc["function"]["name"])

            await self._execute_tool_calls(result.tool_calls, tool_calls_log)

            # Self-correction: detect tool errors, inject reflection hint
            correction_hint = self._check_tool_errors(tool_calls_log)
            if correction_hint:
                self.context.add_message("user", correction_hint)
                logger.info(f"Self-correction #{self._correction_count}: injected reflection hint")

        # Max rounds reached
        fallback_msg = "Reached maximum tool call rounds. Here's what I found so far."
        self.context.add_message("assistant", fallback_msg)
        self.context.task_brief = ""
        self.context.plan_context = ""
        await self.context.maybe_summarize()
        await self.memory.auto_save(query, fallback_msg)
        stats = self.get_session_stats()
        logger.info(f"Session: {stats['total_tokens']} tokens across {stats['requests']} requests")
        yield ("text", fallback_msg)

    # --- Parallel execution ---

    async def _run_parallel(
        self,
        content: str | list,
        parallel_plan,
        provider,
        model: str,
        memory_context: str,
        cancel_check: Callable[[], bool] | None = None,
        streaming: bool = False,
    ) -> AsyncGenerator[tuple[str, str], None]:
        """Execute a parallel plan via SubAgentCoordinator, then synthesize results."""
        from config import settings

        yield ("parallel_plan", json.dumps(parallel_plan.to_dict()))

        event_queue: asyncio.Queue = asyncio.Queue()

        def on_event(event: dict):
            event_queue.put_nowait(event)

        coordinator = SubAgentCoordinator(
            router=self.router,
            tool_registry=self.tools,
            max_concurrent=settings.subagent_max_concurrent,
            max_rounds=settings.subagent_max_rounds,
            timeout=settings.subagent_timeout,
            on_event=on_event,
        )

        coord_task = asyncio.create_task(coordinator.execute(parallel_plan))

        # Yield progress events while coordinator runs
        while not coord_task.done():
            try:
                event = await asyncio.wait_for(event_queue.get(), timeout=0.5)
                yield ("subagent_event", json.dumps(event))
            except asyncio.TimeoutError:
                pass
            if cancel_check and cancel_check():
                coord_task.cancel()
                return

        # Drain remaining events
        while not event_queue.empty():
            event = event_queue.get_nowait()
            yield ("subagent_event", json.dumps(event))

        try:
            results = coord_task.result()
        except (Exception, asyncio.CancelledError) as e:
            logger.error(f"Parallel coordinator failed: {e}")
            yield ("error", f"Parallel execution failed: {e}")
            return

        yield ("parallel_plan_complete", json.dumps(parallel_plan.to_dict()))

        # Build synthesis prompt and get final response
        synthesis = ResultAggregator.build_synthesis_prompt(
            parallel_plan.task, results
        )

        query = content if isinstance(content, str) else "multimodal message"

        base_messages = self.context.get_messages(memory_context)
        synthesis_messages = base_messages + [{"role": "user", "content": synthesis}]

        if streaming and provider.supports_streaming:
            accumulated = []
            try:
                async for chunk in provider.stream(synthesis_messages, model):
                    if cancel_check and cancel_check():
                        break
                    accumulated.append(chunk)
                    yield ("chunk", chunk)
                full_response = "".join(accumulated)
            except Exception as e:
                logger.error(f"Parallel synthesis streaming failed: {e}")
                full_response = "".join(accumulated) or "Error synthesizing results."
                if not accumulated:
                    yield ("text", full_response)
        else:
            try:
                result, _, _ = await self._get_completion(
                    provider, model,
                    synthesis_messages,
                    [], TaskType.CHAT, prefer_light=False,
                )
                full_response = result.content if result else "No synthesis generated."
            except Exception as e:
                full_response = f"Synthesis error: {e}"
            yield ("text", full_response)

        self.context.add_message("assistant", full_response)
        self.context.task_brief = ""
        self.context.plan_context = ""
        await self.context.maybe_summarize()
        await self.memory.auto_save(query, full_response)

        stats = self.get_session_stats()
        total_subagent_tokens = sum(r.tokens_used for r in results)
        self._total_subagent_tokens += total_subagent_tokens
        logger.info(
            f"Parallel session: {stats['total_tokens']} orchestrator tokens + "
            f"{total_subagent_tokens} subagent tokens across {len(results)} sub-tasks"
        )

    # --- Public API: thin wrappers over _agent_loop ---

    async def process_message(self, content: str | list, force_light: bool | None = None) -> str:
        """Process a user message through the full agent loop. Returns the final text response."""
        await asyncio.wait_for(self._lock.acquire(), timeout=120)
        try:
            result = ""
            async for event_type, data in self._agent_loop(content, force_light=force_light):
                if event_type in ("text", "skill", "error"):
                    result = data
                elif event_type == "chunk":
                    result += data
            return result or "No response generated."
        finally:
            self._lock.release()

    async def process_message_stream(
        self,
        content: str | list,
        cancel_check: Callable[[], bool] | None = None,
        force_light: bool | None = None,
    ) -> AsyncGenerator[str, None]:
        """Process a user message, streaming the final response as text chunks."""
        await asyncio.wait_for(self._lock.acquire(), timeout=120)
        try:
            async for event_type, data in self._agent_loop(
                content, force_light=force_light, cancel_check=cancel_check, streaming=True,
            ):
                if event_type == "tool":
                    yield TOOL_MARKER.format(name=data)
                elif event_type in ("plan", "plan_step", "plan_complete",
                                    "parallel_plan", "parallel_plan_complete", "subagent_event"):
                    yield f"\ue000{event_type.upper()}:{data}\ue000"
                elif event_type in ("text", "chunk", "skill", "error"):
                    yield data
        finally:
            self._lock.release()
