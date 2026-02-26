import asyncio
import json
import logging
from typing import AsyncGenerator, Callable, Optional
from providers.base import TaskType, CompletionResult
from core.router import ProviderRouter, COOLDOWN_TPM, COOLDOWN_RATE_LIMIT, COOLDOWN_ERROR
from core.context import ConversationContext
from tools.registry import ToolRegistry
from memory.manager import MemoryManager
from core.skills import SkillRouter
from utils.translator import Translator

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 10
MAX_AUTO_CONTINUES = 2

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
        # "напиши/реализуй/создай" is CODING only if combined with code context
        if any(kw in text for kw in ["напиши", "реализуй", "создай"]):
            code_context = ["скрипт", "код", "функци", "програм", "класс", "модуль", "бот", "сервер", "api", "парсер", "script", "code", "bot", "parser", "crawler", "сервис", "утилит", "тул", "tool"]
            if any(ctx in text for ctx in code_context):
                return TaskType.CODING
        if any(kw in text for kw in ["think", "analyze", "reason", "explain why", "compare", "подумай", "объясни почему", "проанализируй", "сравни", "разбери"]):
            return TaskType.REASONING
        return TaskType.CHAT

    def _is_simple_task(self, content: str | list, task_type: TaskType | None = None) -> bool:
        """Detect if task is simple enough for a light model.

        CODING and REASONING tasks are never simple.
        """
        if isinstance(content, list):
            return False

        # If task type is coding or reasoning — always heavy
        if task_type is None:
            task_type = self._detect_task_type(content)
        if task_type in (TaskType.CODING, TaskType.REASONING):
            return False

        text = content.strip().lower()
        # Short messages are usually simple
        if len(text) < 50:
            return True
        # Direct tool-trigger phrases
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
        """Select tool schema based on task complexity.

        Simple tasks get compact schema (~4-5 tools, ~500 tokens).
        Complex tasks get full filtered schema (~14+ tools).
        """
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
        # Long responses are likely substantive — skip
        if len(text) > 600:
            return False
        # If it contains code blocks — it's a real answer, not acknowledgment
        if "```" in content:
            return False
        # Short acknowledgment: <500 chars and contains an acknowledgment phrase
        if len(text) < 500 and any(p in text for p in _AUTO_CONTINUE_PHRASES):
            return True
        # Plan/outline without substantive content
        if any(marker in text for marker in _PLAN_MARKERS):
            # Must NOT contain actual code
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
            self.router.set_cooldown(provider_name, COOLDOWN_ERROR)

    async def _get_completion(self, provider, model, messages, tools_schema, task_type, prefer_light=False, max_tier: int = 3):
        """Single completion attempt with one fallback on provider failure."""
        needs_tools = bool(tools_schema)
        try:
            return await provider.complete(
                messages=messages,
                model=model,
                tools=tools_schema if tools_schema else None,
            ), provider, model
        except Exception as e:
            self._classify_and_set_cooldown(provider.name, e)
            route = self.router.select_provider(task_type, prefer_light=prefer_light, needs_tools=needs_tools, max_tier=max_tier)
            if not route:
                return None, None, None
            fallback_provider, fallback_model = route
            logger.info(f"Falling back to {fallback_provider.name}/{fallback_model}")
            result = await fallback_provider.complete(
                messages=messages,
                model=fallback_model,
                tools=tools_schema if tools_schema else None,
            )
            return result, fallback_provider, fallback_model

    def _build_task_brief(self, content: str | list, task_type: TaskType, tool_calls_log: list[str]) -> str:
        text = content if isinstance(content, str) else "multimodal message"
        brief = f"Task: {text[:150]}\nType: {task_type.value}"
        if tool_calls_log:
            brief += f"\nTools used: {', '.join(tool_calls_log[-5:])}"
        return brief

    def _maybe_reroute(self, provider, task_type, prefer_light, tools_schema, max_tier: int = 3):
        """Check if current provider still has TPM budget; re-route if not."""
        estimated = _estimate_tokens(0, len(tools_schema)) + 1500  # base context estimate
        if provider.has_tpm_budget(estimated):
            return None
        logger.info(f"Provider {provider.name} low on TPM, attempting re-route")
        return self.router.select_provider(
            task_type, prefer_light=prefer_light, estimated_tokens=estimated, needs_tools=bool(tools_schema), max_tier=max_tier
        )

    async def process_message(self, content: str | list, force_light: bool | None = None) -> str:
        """Process a user message through the full agent loop.

        Returns the final text response.
        """
        await asyncio.wait_for(self._lock.acquire(), timeout=120)
        try:
            # Translate Russian user input to English for token efficiency
            context_content = content
            if self.translator and isinstance(content, str):
                context_content, _ = await self.translator.to_english(content)

            # Skill shortcut — bypass agent loop for simple commands
            skill_result = await self._try_skill_shortcut(content)
            if skill_result is not None:
                self.context.add_message("user", context_content)
                self.context.add_message("assistant", skill_result)
                query = content if isinstance(content, str) else "skill"
                await self.memory.auto_save(query, skill_result)
                return skill_result

            self.context.add_message("user", context_content)

            # Fetch relevant memories (use original for better match)
            query = content if isinstance(content, str) else "multimodal message"
            memory_context = await self.memory.get_relevant_context(query)

            task_type = self._detect_task_type(content)
            prefer_light = self._is_simple_task(content, task_type)
            if force_light is not None:
                prefer_light = force_light

            # Use original content for tool keyword matching (has both RU+EN keywords)
            user_text = content if isinstance(content, str) else ""
            tools_schema = self._select_tools_schema(user_text, prefer_light)

            # Simple chat tasks (greetings, poems, stories) don't need tools
            if prefer_light and task_type == TaskType.CHAT:
                tools_schema = []

            # Estimate tokens for initial provider selection
            estimated = _estimate_tokens(len(str(context_content)), len(tools_schema)) + 1500
            route = self.router.select_provider(task_type, prefer_light=prefer_light, estimated_tokens=estimated, needs_tools=bool(tools_schema))
            if not route:
                # Fallback: try without tools — model will answer from general knowledge
                route = self.router.select_provider(task_type, prefer_light=True, estimated_tokens=estimated)
                if not route:
                    return "All AI providers are currently unavailable. Please try again later."
                tools_schema = []  # disable tools for this request
                logger.warning("No tool-capable provider available, falling back to no-tools mode")

            provider, model = route
            model_tiers = getattr(provider, 'model_tiers', {})
            original_tier = model_tiers.get(model, 2)

            # Agent loop: keep calling LLM until no more tool calls
            auto_continues = 0
            tool_calls_log: list[str] = []
            for round_num in range(MAX_TOOL_ROUNDS):
                # Between rounds: check TPM budget, re-route if needed
                if round_num > 0:
                    new_route = self._maybe_reroute(provider, task_type, prefer_light, tools_schema, max_tier=original_tier)
                    if new_route:
                        provider, model = new_route
                        self.context.task_brief = self._build_task_brief(content, task_type, tool_calls_log)
                        logger.info(f"Re-routed to {provider.name}/{model} mid-loop (round {round_num}), task_brief set")

                messages = self.context.get_messages(memory_context)

                result, provider, model = await self._get_completion(
                    provider, model, messages, tools_schema, task_type, prefer_light, max_tier=original_tier,
                )
                if result is None:
                    # Return partial results if any tool work was done
                    tool_msgs = [m for m in self.context.messages[-10:] if m.role == "tool"]
                    if tool_msgs:
                        partial = "Providers temporarily unavailable. Partial results:\n"
                        for m in tool_msgs:
                            content_str = m.content if isinstance(m.content, str) else str(m.content)
                            partial += f"- {content_str[:200]}\n"
                        return partial
                    return "All AI providers temporarily unavailable. Try again in a minute."
                logger.info(f"LLM response: {result.provider}/{result.model}, content={len(result.content)}ch, tools={len(result.tool_calls)}")

                if not result.tool_calls:
                    # Check if this is an intermediate acknowledgment that needs auto-continue
                    if (auto_continues < MAX_AUTO_CONTINUES
                            and self._is_intermediate_response(result.content, task_type, bool(tools_schema))):
                        logger.info(f"Auto-continuing (round {round_num}, auto_continues={auto_continues}): {result.content[:80]!r}")
                        self.context.add_message("assistant", result.content)
                        self.context.add_message("user", "Continue. Execute the task using available tools.")
                        auto_continues += 1
                        continue
                    # Final response, no more tool calls
                    self.context.add_message("assistant", result.content)
                    self.context.task_brief = ""
                    await self.context.maybe_summarize()
                    # Save to memory in background
                    await self.memory.auto_save(query, result.content)
                    return result.content

                # Process tool calls
                self.context.add_assistant_tool_calls(result.content, result.tool_calls)

                for tc in result.tool_calls:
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

                    logger.info(f"Tool call: {func_name}({args})")
                    try:
                        tool_result = await self.tools.execute(func_name, args)
                    except Exception as e:
                        logger.error(f"Tool {func_name} failed: {e}")
                        tool_result = f"Error executing {func_name}: {e}"
                    self.context.add_tool_result(tc["id"], str(tool_result))
                    tool_calls_log.append(f"{func_name}({list(args.keys())})")

            fallback_msg = "Reached maximum tool call rounds. Here's what I found so far."
            self.context.add_message("assistant", fallback_msg)
            self.context.task_brief = ""
            await self.context.maybe_summarize()
            await self.memory.auto_save(query, fallback_msg)
            return fallback_msg
        finally:
            self._lock.release()

    async def process_message_stream(
        self,
        content: str | list,
        cancel_check: Callable[[], bool] | None = None,
        force_light: bool | None = None,
    ) -> AsyncGenerator[str, None]:
        """Process a user message, streaming the final response as text chunks.

        Strategy:
        - First call uses complete() WITH tools to detect if tools are needed.
        - If no tools: we already have the full response, yield it at once.
        - If tools were used: run all tool rounds via complete(), then stream
          the final response via stream() (no tools) for real-time display.
        - Falls back gracefully if streaming fails.
        - cancel_check: optional callable returning True if user requested cancellation.
        """
        await asyncio.wait_for(self._lock.acquire(), timeout=120)
        try:
            # Translate Russian user input to English for token efficiency
            context_content = content
            if self.translator and isinstance(content, str):
                context_content, _ = await self.translator.to_english(content)

            # Skill shortcut — bypass agent loop for simple commands
            skill_result = await self._try_skill_shortcut(content)
            if skill_result is not None:
                self.context.add_message("user", context_content)
                self.context.add_message("assistant", skill_result)
                query = content if isinstance(content, str) else "skill"
                await self.memory.auto_save(query, skill_result)
                yield skill_result
                return

            self.context.add_message("user", context_content)

            query = content if isinstance(content, str) else "multimodal message"
            memory_context = await self.memory.get_relevant_context(query)

            task_type = self._detect_task_type(content)
            prefer_light = self._is_simple_task(content, task_type)
            if force_light is not None:
                prefer_light = force_light

            # Use original content for tool keyword matching (has both RU+EN keywords)
            user_text = content if isinstance(content, str) else ""
            tools_schema = self._select_tools_schema(user_text, prefer_light)

            # Simple chat tasks (greetings, poems, stories) don't need tools
            if prefer_light and task_type == TaskType.CHAT:
                tools_schema = []

            # Estimate tokens for initial provider selection
            estimated = _estimate_tokens(len(str(context_content)), len(tools_schema)) + 1500
            route = self.router.select_provider(task_type, prefer_light=prefer_light, estimated_tokens=estimated, needs_tools=bool(tools_schema))
            if not route:
                # Fallback: try without tools — model will answer from general knowledge
                route = self.router.select_provider(task_type, prefer_light=True, estimated_tokens=estimated)
                if not route:
                    yield "All AI providers are currently unavailable. Please try again later."
                    return
                tools_schema = []  # disable tools for this request
                logger.warning("No tool-capable provider available, falling back to no-tools mode")

            provider, model = route
            had_tool_calls = False
            auto_continues = 0
            tool_calls_log: list[str] = []
            model_tiers = getattr(provider, 'model_tiers', {})
            original_tier = model_tiers.get(model, 2)

            for round_num in range(MAX_TOOL_ROUNDS):
                # Check cancellation between tool rounds
                if cancel_check and cancel_check():
                    self.context.task_brief = ""
                    return

                # Between rounds: check TPM budget, re-route if needed
                if round_num > 0:
                    new_route = self._maybe_reroute(provider, task_type, prefer_light, tools_schema, max_tier=original_tier)
                    if new_route:
                        provider, model = new_route
                        self.context.task_brief = self._build_task_brief(content, task_type, tool_calls_log)
                        logger.info(f"Re-routed to {provider.name}/{model} mid-loop (round {round_num}), task_brief set")

                messages = self.context.get_messages(memory_context)

                try:
                    result, provider, model = await self._get_completion(
                        provider, model, messages, tools_schema, task_type, prefer_light, max_tier=original_tier,
                    )
                except Exception as e:
                    yield f"Error: {e}"
                    return
                if result is None:
                    # Return partial results if any tool work was done
                    tool_msgs = [m for m in self.context.messages[-10:] if m.role == "tool"]
                    if tool_msgs:
                        partial = "Providers temporarily unavailable. Partial results:\n"
                        for m in tool_msgs:
                            content_str = m.content if isinstance(m.content, str) else str(m.content)
                            partial += f"- {content_str[:200]}\n"
                        yield partial
                    else:
                        yield "All AI providers temporarily unavailable. Try again in a minute."
                    return
                logger.info(f"LLM response: {result.provider}/{result.model}, content={len(result.content)}ch, tools={len(result.tool_calls)}")

                if not result.tool_calls:
                    # Check if this is an intermediate acknowledgment that needs auto-continue
                    if (auto_continues < MAX_AUTO_CONTINUES
                            and self._is_intermediate_response(result.content, task_type, bool(tools_schema))):
                        logger.info(f"Auto-continuing stream (round {round_num}, auto_continues={auto_continues}): {result.content[:80]!r}")
                        self.context.add_message("assistant", result.content)
                        self.context.add_message("user", "Continue. Execute the task using available tools.")
                        auto_continues += 1
                        yield TOOL_MARKER.format(name="auto_continue")
                        continue

                    if had_tool_calls and provider.supports_streaming:
                        # After tool rounds, stream the final answer for real-time UX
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
                                yield chunk
                            full_response = "".join(accumulated)
                        except Exception as e:
                            logger.error(f"Streaming failed for {provider.name}: {e}")
                            full_response = "".join(accumulated)
                            if not full_response:
                                # Nothing received from stream, use complete() result
                                yield result.content
                                full_response = result.content
                    else:
                        # No tool calls were made, or provider doesn't stream — yield at once
                        yield result.content
                        full_response = result.content

                    self.context.add_message("assistant", full_response)
                    self.context.task_brief = ""
                    await self.context.maybe_summarize()
                    await self.memory.auto_save(query, full_response)
                    return

                # Process tool calls
                had_tool_calls = True
                self.context.add_assistant_tool_calls(result.content, result.tool_calls)

                for tc in result.tool_calls:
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

                    # Yield tool marker for UI indication
                    yield TOOL_MARKER.format(name=func_name)

                    logger.info(f"Tool call: {func_name}({args})")
                    try:
                        tool_result = await self.tools.execute(func_name, args)
                    except Exception as e:
                        logger.error(f"Tool {func_name} failed: {e}")
                        tool_result = f"Error executing {func_name}: {e}"
                    self.context.add_tool_result(tc["id"], str(tool_result))
                    tool_calls_log.append(f"{func_name}({list(args.keys())})")

            fallback_msg = "Reached maximum tool call rounds. Here's what I found so far."
            self.context.add_message("assistant", fallback_msg)
            self.context.task_brief = ""
            await self.context.maybe_summarize()
            await self.memory.auto_save(query, fallback_msg)
            yield fallback_msg
        finally:
            self._lock.release()
