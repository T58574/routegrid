import asyncio
import json
import logging
import os
import time
from datetime import datetime
from typing import AsyncGenerator, Callable, Optional
from providers.base import TaskType, CompletionResult
from core.router import (
    ProviderRouter,
    COOLDOWN_TPM,
    COOLDOWN_RATE_LIMIT,
    COOLDOWN_ERROR,
)
from core.context import ConversationContext, MAX_TOOL_RESULT_LENGTH
from tools.registry import ToolRegistry
from memory.manager import MemoryManager
from core.skills import SkillRouter
from core.planner import AgentPlanner, complexity_to_routing
from core.subagent import SubAgentCoordinator, ResultAggregator
from core.agentic_loop import AgenticLoop
from utils.translator import Translator
from memory.timeline import log_activity
from core.hooks import HookEvent

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 10
MAX_AUTO_CONTINUES = 1
TOOL_TIMEOUT = 30
MAX_SELF_CORRECTIONS = 3
MAX_TOOL_RETRIES = 2

# Special marker for tool call indication (Unicode PUA delimited — safe for Telegram/logging/SQLite)
TOOL_MARKER = "\ue000TOOL:{name}\ue000"
ACTIVITY_MARKER = "\ue000ACTIVITY_LOG:{data}\ue000"

_AUTO_CONTINUE_PHRASES = [
    "понял",
    "хорошо",
    "окей",
    "конечно",
    "сейчас",
    "приступаю",
    "начинаю",
    "выполняю",
    "давай",
    "давайте",
    "напишу",
    "создам",
    "сделаю",
    "реализую",
    "подготовлю",
    "могу помочь",
    "помогу",
    "разберу",
    "попробую",
    "understood",
    "sure",
    "of course",
    "alright",
    "i'll",
    "i will",
    "let me",
    "starting",
    "proceeding",
]

_PLAN_MARKERS = [
    "план:",
    "шаги:",
    "steps:",
    "plan:",
    "1.",
    "1)",
    "- [",
    "во-первых",
    "первым делом",
    "сначала",
    "для начала",
    "для этого",
    "нужно будет",
    "потребуется",
]


def _is_valid_tool_args(args: dict) -> bool:
    """Return False if any string value contains corrupted Unicode (control chars, PUA, null bytes)."""

    def check_str(s: str) -> bool:
        if "\x00" in s:
            return False
        bad = sum(
            1
            for c in s
            if (
                ord(c) <= 0x1F or 0x7F <= ord(c) <= 0x9F or (0xE001 <= ord(c) <= 0xF8FF)
            )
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
        hook_manager=None,
        session_manager=None,
        habit_tracker=None,
        instinct_engine=None,
        soul_engine=None,
        memory_extractor=None,
    ):
        self.router = router
        self.tools = tool_registry
        self.memory = memory_manager
        self.context = context or ConversationContext()
        self._lock = asyncio.Lock()
        self.skill_router = skill_router
        self.translator = translator
        self.hooks = hook_manager
        self.session_manager = session_manager
        self.habit_tracker = habit_tracker
        self.instinct_engine = instinct_engine
        self.soul_engine = soul_engine
        self._extractor = memory_extractor
        self._planner = AgentPlanner()
        self._total_input_tokens = 0
        self._total_output_tokens = 0
        self._total_requests = 0
        self._total_subagent_tokens = 0
        self._providers_used: set[str] = set()
        self._error_tracker: dict[str, int] = {}
        self._correction_count = 0
        self._last_provider = ""
        self._last_model = ""
        self._last_input_tokens = 0
        self._last_context_window = 0
        # Per-message token counters (reset at start of each _agent_loop)
        self._msg_input_tokens = 0
        self._msg_output_tokens = 0
        self._session_id: str = "default"
        self._session_start_time: float = 0.0

    async def start(self) -> None:
        """Initialize session manager and inject last session summary into context."""
        if not self.session_manager:
            return
        session_id = await self.session_manager.start_session()
        self.set_session_id(session_id)
        last_summary = await self.session_manager.get_last_session_summary()
        if last_summary:
            self.context.task_brief = f"Previous session summary: {last_summary}"

    def set_session_id(self, session_id: str) -> None:
        self._session_id = session_id

    async def load_session(self, session_id: str, history: list[dict]) -> None:
        """Switch to a different chat session. Clears live context and loads history from DB."""
        self.context.load_from_history(history)
        self._session_id = session_id
        self._correction_count = 0
        self._error_tracker.clear()
        self._msg_input_tokens = 0
        self._msg_output_tokens = 0
        await self.context.refresh_session_context()
        logger.info(
            f"Switched to session {session_id} ({len(history)} messages loaded)"
        )

    async def _safe_extract(self, user_msg: str, assistant_msg: str) -> None:
        """Fire-and-forget memory extraction from conversation."""
        try:
            session_id = getattr(self, "_session_id", "")
            count = await self._extractor.extract_from_exchange(
                user_msg, assistant_msg, session_id
            )
            if count > 0 and self._extractor._core:
                await self.context.refresh_core_memory(self._extractor._core)
        except Exception as e:
            logger.debug(f"Memory extraction error (non-fatal): {e}")

    def get_session_stats(self) -> dict:
        return {
            "input_tokens": self._msg_input_tokens,
            "output_tokens": self._msg_output_tokens,
            "total_tokens": self._msg_input_tokens + self._msg_output_tokens,
            "total_session_input": self._total_input_tokens,
            "total_session_output": self._total_output_tokens,
            "total_session_tokens": self._total_input_tokens
            + self._total_output_tokens,
            "requests": self._total_requests,
            "providers_used": list(self._providers_used),
            "subagent_tokens": self._total_subagent_tokens,
            "last_provider": self._last_provider,
            "last_model": self._last_model,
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
            logger.warning(
                f"Skill {match.skill_name} failed: {e}, falling back to agent"
            )
            return None

    async def _try_macro_trigger(self, content: str | list) -> str | None:
        """Check if message matches any macro trigger phrase. Executes macro actions if matched."""
        if not isinstance(content, str):
            return None
        text = content.strip().lower()
        if not text:
            return None
        try:
            from memory.db import get_connection, _db_lock

            async with _db_lock:
                db = await get_connection()
                try:
                    cursor = await db.execute(
                        "SELECT id, name, trigger_phrase, actions FROM macros WHERE active = 1 AND trigger_phrase != ''"
                    )
                    rows = await cursor.fetchall()
                finally:
                    await db.close()

            for row in rows:
                macro_id, name, trigger, actions_json = row
                trigger_lower = trigger.strip().lower()
                if not trigger_lower:
                    continue
                if text.startswith(trigger_lower) or text == trigger_lower:
                    actions = json.loads(actions_json or "[]")
                    results = []
                    for action in actions:
                        atype = action.get("type", "")
                        param = (
                            action.get("param", "")
                            or action.get("url", "")
                            or action.get("content", "")
                            or action.get("app", "")
                            or action.get("message", "")
                        )
                        if atype == "open_url":
                            import webbrowser

                            await asyncio.to_thread(webbrowser.open, param)
                            results.append(f"Opened URL: {param}")
                        elif atype == "send_message":
                            results.append(f"Message: {param}")
                        elif atype == "launch_app":
                            import subprocess

                            try:
                                await asyncio.to_thread(
                                    subprocess.Popen, ["cmd", "/c", "start", "", param]
                                )
                                results.append(f"Launched: {param}")
                            except (FileNotFoundError, OSError) as e:
                                results.append(f"Failed to launch {param}: {e}")
                        elif atype == "notify":
                            results.append(f"Notification: {param}")
                    summary = (
                        "\n".join(f"  - {r}" for r in results)
                        if results
                        else "  (no actions)"
                    )
                    asyncio.ensure_future(
                        log_activity(
                            "macro_executed",
                            name,
                            {"trigger": trigger, "actions_count": len(actions)},
                        )
                    )
                    return f"Macro **{name}** executed:\n{summary}"
            return None
        except Exception as e:
            logger.warning(f"Macro trigger check failed: {e}")
            return None

    def _detect_task_type(self, content: str | list) -> TaskType:
        """Detect task type from user message content."""
        if isinstance(content, list):
            return TaskType.VISION
        text = content.lower()

        # Coding keywords — always coding even if file path present
        code_words = [
            "code",
            "script",
            "function",
            "program",
            "debug",
            "fix",
            "код",
            "скрипт",
            "программ",
            "баг",
            "функци",
            "implement",
            "refactor",
            "api",
            "endpoint",
            "класс",
            "модуль",
            "метод",
            "алгоритм",
        ]
        if any(kw in text for kw in code_words):
            return TaskType.CODING
        if any(kw in text for kw in ["напиши", "реализуй", "создай"]):
            code_context = [
                "скрипт",
                "код",
                "функци",
                "програм",
                "класс",
                "модуль",
                "бот",
                "сервер",
                "api",
                "парсер",
                "script",
                "code",
                "bot",
                "parser",
                "crawler",
                "сервис",
                "утилит",
                "тул",
                "tool",
            ]
            if any(ctx in text for ctx in code_context):
                return TaskType.CODING

        # File path in message + no coding keywords → file analysis, use CHAT
        import re as _re_dt

        if _re_dt.search(r'[A-Za-z]:\\[^\s,\'"]+|/(?:[\w.-]+/)+[\w.-]+\.\w+', content):
            return TaskType.CHAT

        # Real reasoning: comparison, deep analysis, architectural decisions
        reasoning_words = [
            "think",
            "analyze",
            "reason",
            "explain why",
            "compare",
            "review",
            "audit",
            "inspect",
            "подумай",
            "объясни почему",
            "проанализируй",
            "сравни",
            "разбери",
            "план действий",
            "декомпозируй",
            "оцени",
            "find issues",
            "what's wrong",
            "how does it work",
        ]
        if any(kw in text for kw in reasoning_words):
            return TaskType.REASONING
        return TaskType.CHAT

    def _is_simple_task(
        self, content: str | list, task_type: TaskType | None = None
    ) -> bool:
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
            "открой",
            "закрой",
            "запусти",
            "выключи",
            "включи",
            "какая погода",
            "погода в",
            "курс",
            "сколько стоит",
            "новости",
            "напомни",
            "поставь напоминание",
            "создай заметку",
            "список заметок",
            "список задач",
            "скриншот",
            "громкость",
            "статус",
            "время",
            "дата",
            "open",
            "close",
            "launch",
            "weather",
            "volume",
            "screenshot",
            "status",
        ]
        return any(trigger in text for trigger in simple_triggers)

    _CORE_TOOL_NAMES = frozenset(
        {
            "web_search",
            "execute_shell",
            "read_file",
            "fetch_webpage",
            "notes",
            "reminders",
        }
    )
    _FILE_TOOL_NAMES = frozenset(
        {
            "edit_file",
            "create_file",
            "create_folder",
            "delete_file",
            "delete_folder",
            "rename",
            "copy_file",
            "list_directory",
            "list_project",
        }
    )

    def _select_tools_schema(self, user_text: str, is_simple: bool) -> list[dict]:
        """Select tool schema based on task complexity and content."""
        all_tools = self.tools.get_openai_schema(user_message=user_text)

        # File path detected → core + files group only
        import re as _re_ts

        if _re_ts.search(
            r'[A-Za-z]:\\[^\s,\'"]+|/(?:[\w.-]+/)+[\w.-]+\.\w+', user_text
        ):
            allowed = self._CORE_TOOL_NAMES | self._FILE_TOOL_NAMES
            filtered = [t for t in all_tools if t["function"]["name"] in allowed]
            logger.debug(
                f"File task detected: sending {len(filtered)} tools (core+files) instead of {len(all_tools)}"
            )
            return filtered

        # Simple task → core tools only
        if is_simple:
            filtered = [
                t for t in all_tools if t["function"]["name"] in self._CORE_TOOL_NAMES
            ]
            logger.debug(
                f"Simple task: sending {len(filtered)} core tools instead of {len(all_tools)}"
            )
            return filtered

        return all_tools

    def _should_force_tool_use(
        self, user_content: str | list, response: str, tools_available: bool
    ) -> str | None:
        """Detect when model should have used tools but didn't. Returns forcing prompt or None."""
        if not tools_available or not response:
            return None
        text = user_content if isinstance(user_content, str) else ""
        resp = response.strip().lower()

        # 1. File paths in user message → should have used read_file
        import re as _re

        file_paths = _re.findall(
            r'[A-Za-z]:\\[^\s,\'"]+|/(?:[\w.-]+/)+[\w.-]+\.\w+', text
        )
        if file_paths:
            path = file_paths[0]
            return (
                f"STOP speculating. You have read_file tool available. "
                f"Use read_file to read '{path}' NOW. Do not guess file contents."
            )

        # 2. Model is speculating instead of acting
        speculation = [
            "возможно",
            "вероятно",
            "может быть",
            "предполагаю",
            "я думаю что",
            "скорее всего",
            "probably",
            "might be",
            "i think",
            "perhaps",
            "likely",
        ]
        if any(w in resp for w in speculation) and len(resp) > 200:
            return "You are speculating. Use tools to get real data before answering. Act, don't guess."

        # 3. Model produced circular/repetitive thinking without acting
        if (
            resp.count("нужно") >= 3
            or resp.count("необходимо") >= 3
            or resp.count("давайте") >= 3
        ):
            return "Stop planning. Execute NOW using available tools."

        return None

    def _is_intermediate_response(
        self, content: str, task_type: TaskType, tools_available: bool
    ) -> bool:
        """Return True if the LLM response is a pure acknowledgment with no substance."""
        if task_type not in (TaskType.CODING, TaskType.REASONING):
            return False
        if not tools_available:
            return False
        if not content or not content.strip():
            return False
        text = content.strip().lower()
        # Only short responses can be pure acknowledgments
        if len(text) > 200:
            return False
        if "```" in content:
            return False
        # Has file content, data, or factual substance — not an acknowledgment
        _SUBSTANCE_SIGNALS = [
            "содержит",
            "найдено",
            "результат",
            "вот ",
            "класс ",
            "функци",
            "метод",
            "строк",
            "файл содержит",
            "found",
            "result",
            "contains",
        ]
        if any(s in text for s in _SUBSTANCE_SIGNALS):
            return False
        if any(p in text for p in _AUTO_CONTINUE_PHRASES):
            return True
        # Plan with very few items (3+ items = possibly useful, skip auto-continue)
        if any(marker in text for marker in _PLAN_MARKERS):
            if "def " not in text and "import " not in text and "class " not in text:
                item_count = sum(
                    1
                    for line in text.splitlines()
                    if line.strip() and line.strip()[0].isdigit()
                )
                if item_count < 3:
                    return True
        return False

    def _classify_and_set_cooldown(self, provider_name: str, error: Exception) -> None:
        """Classify error type and set appropriate cooldown."""
        error_str = str(error).lower()

        # Daily/long-term exhaustion — long cooldown
        is_daily = (
            ("duration_s" in error_str and "86400" in error_str)
            or ("would exceed" in error_str and "rate limit" in error_str)
            or ("daily" in error_str and ("limit" in error_str or "quota" in error_str))
        )
        if is_daily:
            self.router.set_cooldown(provider_name, 3600)  # 1 hour
            self.router._health[provider_name] = 0.0
            logger.warning(
                f"Provider {provider_name} daily limit exhausted, cooldown 1h"
            )
            return

        is_rate_limit = (
            "429" in error_str
            or "rate_limit" in error_str
            or type(error).__name__ in ("RateLimitError", "HTTPStatusError")
        )
        if is_rate_limit:
            is_tpm = "tokens" in error_str and (
                "per minute" in error_str or "tpm" in error_str
            )
            self.router.report_rate_limit(provider_name, is_tpm)
        else:
            logger.error(f"Provider {provider_name} failed: {error}")
            self.router.report_failure(provider_name)

    async def _get_completion(
        self,
        provider,
        model,
        messages,
        tools_schema,
        task_type,
        prefer_light=False,
        max_tier: int = 3,
        cancel_check=None,
    ):
        """Single completion attempt with one fallback on provider failure."""
        needs_tools = bool(tools_schema)

        async def _do_complete(prov, mod):
            return await prov.complete(
                messages=messages,
                model=mod,
                tools=tools_schema if tools_schema else None,
            )

        async def _with_cancel(prov, mod):
            if not cancel_check:
                return await _do_complete(prov, mod)
            task = asyncio.create_task(_do_complete(prov, mod))
            try:
                while not task.done():
                    if cancel_check():
                        task.cancel()
                        try:
                            await task
                        except (asyncio.CancelledError, Exception):
                            pass
                        raise asyncio.CancelledError("User cancelled")
                    done, _ = await asyncio.wait({task}, timeout=0.5)
                    if done:
                        return task.result()
                return task.result()
            except asyncio.CancelledError:
                raise
            except Exception:
                if not task.done():
                    task.cancel()
                raise

        try:
            t0 = time.monotonic()
            result = await _with_cancel(provider, model)
            elapsed = time.monotonic() - t0
            self.router.report_success(provider.name)
            self.router.report_latency(provider.name, elapsed)
            self._total_input_tokens += result.input_tokens
            self._total_output_tokens += result.output_tokens
            self._msg_input_tokens += result.input_tokens
            self._msg_output_tokens += result.output_tokens
            self._total_requests += 1
            self._providers_used.add(result.provider or provider.name)
            self._last_provider = result.provider or provider.name
            self._last_model = result.model or model
            self._last_input_tokens = result.input_tokens
            self._last_context_window = provider.get_model_context_window(model)
            asyncio.ensure_future(self._record_usage(result))
            return result, provider, model
        except asyncio.CancelledError:
            raise
        except Exception as e:
            self._classify_and_set_cooldown(provider.name, e)
            tried = {provider.name}

            # Try up to 3 fallback providers before giving up
            for attempt in range(3):
                route = self.router.select_provider(
                    task_type,
                    prefer_light=prefer_light if attempt == 0 else True,
                    needs_tools=needs_tools,
                    # Don't restrict tier on fallback — find anything that works
                )
                if route and route[0].name in tried:
                    # Already tried this provider, skip it
                    route = self.router.select_provider(
                        task_type,
                        prefer_light=True,
                        needs_tools=needs_tools if attempt == 0 else False,
                    )
                if not route or route[0].name in tried:
                    break
                fallback_provider, fallback_model = route
                tried.add(fallback_provider.name)
                logger.info(
                    f"Fallback attempt {attempt + 1}: {fallback_provider.name}/{fallback_model}"
                )
                asyncio.ensure_future(
                    log_activity(
                        "model_switched",
                        f"Switched to {fallback_provider.name}/{fallback_model}",
                        {
                            "from_provider": provider.name,
                            "to_provider": fallback_provider.name,
                            "to_model": fallback_model,
                        },
                    )
                )
                try:
                    t0 = time.monotonic()
                    result = await _with_cancel(fallback_provider, fallback_model)
                    elapsed = time.monotonic() - t0
                    self.router.report_success(fallback_provider.name)
                    self.router.report_latency(fallback_provider.name, elapsed)
                    self._total_input_tokens += result.input_tokens
                    self._total_output_tokens += result.output_tokens
                    self._msg_input_tokens += result.input_tokens
                    self._msg_output_tokens += result.output_tokens
                    self._total_requests += 1
                    self._providers_used.add(result.provider or fallback_provider.name)
                    self._last_provider = result.provider or fallback_provider.name
                    self._last_model = result.model or fallback_model
                    self._last_input_tokens = result.input_tokens
                    self._last_context_window = (
                        fallback_provider.get_model_context_window(fallback_model)
                    )
                    asyncio.ensure_future(self._record_usage(result))
                    return result, fallback_provider, fallback_model
                except asyncio.CancelledError:
                    raise
                except Exception as e2:
                    logger.warning(
                        f"Fallback {fallback_provider.name}/{fallback_model} failed: {e2}"
                    )
                    self._classify_and_set_cooldown(fallback_provider.name, e2)
                    continue

            return None, None, None

    def _get_model_price(self, model: str, provider: str) -> tuple[float, float]:
        if not hasattr(self, "_price_cache"):
            try:
                import yaml

                yaml_path = os.path.join(
                    os.path.dirname(os.path.dirname(__file__)), "data", "models.yaml"
                )
                with open(yaml_path) as f:
                    cfg = yaml.safe_load(f)
                self._price_cache = {
                    k: (
                        v.get("input_price_per_1m", 0.0),
                        v.get("output_price_per_1m", 0.0),
                    )
                    for k, v in cfg.get("model_metadata", {}).items()
                }
            except Exception as e:
                logger.warning(f"Failed to load model pricing from models.yaml: {e}")
                self._price_cache = {}
        return self._price_cache.get(model, (0.0, 0.0))

    async def _record_usage(self, result: CompletionResult) -> None:
        try:
            from memory.budget import record_usage

            price_in, price_out = self._get_model_price(
                result.model or self._last_model, result.provider or self._last_provider
            )
            cost = (result.input_tokens / 1_000_000) * price_in + (
                result.output_tokens / 1_000_000
            ) * price_out
            await record_usage(
                provider=result.provider or self._last_provider,
                model=result.model or self._last_model,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                cost_usd=cost,
                session_id=self._session_id,
            )
        except Exception as e:
            logger.debug(f"Usage recording failed: {e}")

    def _build_task_brief(
        self, content: str | list, task_type: TaskType, tool_calls_log: list[str]
    ) -> str:
        text = content if isinstance(content, str) else "multimodal message"
        brief = f"Task: {text[:150]}\nType: {task_type.value}"
        if tool_calls_log:
            brief += f"\nTools used: {', '.join(tool_calls_log[-5:])}"
        return brief

    def _maybe_reroute(
        self, provider, task_type, prefer_light, tools_schema, max_tier: int = 3
    ):
        """Check if current provider still has TPM budget; re-route if not."""
        estimated = _estimate_tokens(0, len(tools_schema)) + 1500
        if provider.has_tpm_budget(estimated):
            return None
        logger.info(f"Provider {provider.name} low on TPM, attempting re-route")
        return self.router.select_provider(
            task_type,
            prefer_light=prefer_light,
            estimated_tokens=estimated,
            needs_tools=bool(tools_schema),
            max_tier=max_tier,
        )

    _FILE_TOOLS_WITH_PATH = frozenset(
        {
            "read_file",
            "edit_file",
            "create_file",
            "verify_code",
        }
    )

    def _detect_and_load_project(self, file_path: str) -> None:
        """Walk up from file_path looking for a project root (.git or CLAUDE.md), load its docs."""
        try:
            resolved = os.path.abspath(file_path)
            # If path points to a file, start from its directory
            if os.path.isfile(resolved):
                current = os.path.dirname(resolved)
            else:
                current = resolved

            for _ in range(10):
                if not current or current == os.path.dirname(current):
                    break
                has_git = os.path.isdir(os.path.join(current, ".git"))
                has_claude = os.path.isfile(os.path.join(current, "CLAUDE.md"))
                has_nexus = os.path.isfile(os.path.join(current, "NEXUS.md"))
                if has_git or has_claude or has_nexus:
                    loaded = self.context.load_working_project(current)
                    if loaded:
                        logger.info(f"Working project detected: {current}")
                    return
                current = os.path.dirname(current)
        except Exception as e:
            logger.debug(f"Project detection failed for {file_path}: {e}")

    async def _execute_tool_calls(
        self,
        tool_calls: list,
        tool_calls_log: list[str],
        _tool_call_cache: dict[str, str] | None = None,
    ) -> list[tuple[str, str, str]]:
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
                self.context.add_tool_result(
                    tc["id"], "Error: corrupted arguments, please retry with valid text"
                )
                continue

            # Duplicate detection: skip if same tool+args was already called this message
            if _tool_call_cache is not None:
                cache_key = f"{func_name}:{json.dumps(args, sort_keys=True)}"
                if cache_key in _tool_call_cache:
                    cached_result = _tool_call_cache[cache_key]
                    logger.warning(f"Skipping duplicate tool call: {func_name}({args})")
                    self.context.add_tool_result(
                        tc["id"],
                        f"[Duplicate call — you already called {func_name} with these args. Use previous result.]\n{cached_result[:MAX_TOOL_RESULT_LENGTH]}",
                    )
                    continue

            valid_calls.append((tc["id"], func_name, args))

        if not valid_calls:
            return []

        async def _run_one(
            tool_id: str, func_name: str, args: dict
        ) -> tuple[str, str, dict, str]:
            logger.info(f"Tool call: {func_name}({args})")
            if self.hooks:
                pre_results = await self.hooks.fire(
                    HookEvent.PRE_TOOL_USE,
                    {
                        "tool_name": func_name,
                        "tool_args": args,
                    },
                )
                if any(r.block for r in pre_results):
                    blocked_msg = next(
                        (r.message for r in pre_results if r.block), "Blocked by hook"
                    )
                    return tool_id, func_name, args, f"Error: {blocked_msg}"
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
            result = str(result)
            if self.hooks:
                post_results = await self.hooks.fire(
                    HookEvent.POST_TOOL_USE,
                    {
                        "tool_name": func_name,
                        "tool_args": args,
                        "tool_result": result,
                    },
                )
                for pr in post_results:
                    if pr.message:
                        result += f"\n[Hook: {pr.message}]"
            return tool_id, func_name, args, result

        tasks = [_run_one(tid, fn, a) for tid, fn, a in valid_calls]
        results = await asyncio.gather(*tasks)

        tool_results_out: list[tuple[str, str, str]] = []
        for tool_id, func_name, args, tool_result in results:
            self.context.add_tool_result(tool_id, tool_result)
            self.context.track_tool_call(func_name)
            tool_calls_log.append(f"{func_name}({list(args.keys())})")
            if self.session_manager:
                self.session_manager.record_tool(func_name)
            asyncio.ensure_future(
                log_activity(
                    "tool_call",
                    func_name,
                    {
                        "args": list(args.keys()),
                        "provider": self._last_provider,
                        "model": self._last_model,
                    },
                )
            )
            tool_results_out.append((tool_id, func_name, tool_result))
            # Detect working project from file tool paths (only on success)
            if func_name in self._FILE_TOOLS_WITH_PATH and not tool_result.startswith(
                "Error"
            ):
                path_arg = args.get("path") or args.get("file_path") or ""
                if path_arg:
                    self._detect_and_load_project(path_arg)
            # Store in cache for duplicate detection
            if _tool_call_cache is not None:
                cache_key = f"{func_name}:{json.dumps(args, sort_keys=True)}"
                _tool_call_cache[cache_key] = tool_result

        if self.context._needs_compaction:
            await self.context.strategic_compact()

        return tool_results_out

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
            tn for tn, count in self._error_tracker.items() if count >= MAX_TOOL_RETRIES
        ]

        hint_parts = ["[Self-correction] Previous tool call(s) returned errors:"]
        for err in errors[:3]:
            hint_parts.append(f"- {err[:200]}")

        hint_parts.append("\nAnalyze what went wrong. Consider:")
        hint_parts.append("- Are the arguments correct? (types, paths, values)")
        hint_parts.append(
            "- Is there an alternative approach to achieve the same goal?"
        )
        hint_parts.append("- Can you use a different tool instead?")

        if repeated_failures:
            hint_parts.append(
                f"\nTools failing repeatedly: {', '.join(set(repeated_failures))}. Try a DIFFERENT approach — do NOT retry these with the same strategy."
            )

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
        self._msg_input_tokens = 0
        self._msg_output_tokens = 0
        self._session_start_time = time.monotonic()
        asyncio.ensure_future(log_activity("session_start", "Chat session started"))
        if self.hooks:
            await self.hooks.fire(
                HookEvent.SESSION_START,
                {
                    "user_message": content
                    if isinstance(content, str)
                    else "multimodal",
                    "session_id": self._session_id,
                },
            )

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

        # --- Macro trigger check ---
        macro_result = await self._try_macro_trigger(content)
        if macro_result is not None:
            self.context.add_message("user", context_content)
            self.context.add_message("assistant", macro_result)
            yield ("skill", macro_result)
            return

        self.context.add_message("user", context_content)

        # Refresh soul context with sentiment detection (zero LLM cost)
        if self.soul_engine:
            from config import settings as _cfg

            user_text_for_sentiment = ""
            if _cfg.soul_mood_adaptation and isinstance(content, str):
                user_text_for_sentiment = content
            await self.context.refresh_soul_context(
                self.soul_engine, user_text_for_sentiment
            )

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
        estimated = (
            _estimate_tokens(len(str(context_content)), len(tools_schema)) + 1500
        )
        route = self.router.select_provider(
            task_type,
            prefer_light=prefer_light,
            estimated_tokens=estimated,
            needs_tools=bool(tools_schema),
        )
        if not route:
            route = self.router.select_provider(
                task_type, prefer_light=True, estimated_tokens=estimated
            )
            if not route:
                yield (
                    "error",
                    "All AI providers are currently unavailable. Please try again later.",
                )
                return
            tools_schema = []
            logger.warning(
                "No tool-capable provider available, falling back to no-tools mode"
            )

        provider, model = route
        yield (
            "activity_log",
            json.dumps(
                {
                    "event": "provider_select",
                    "provider": provider.name,
                    "model": model,
                    "task": task_type.value if task_type else "chat",
                    "ts": datetime.now().isoformat(),
                }
            ),
        )

        # --- Planning: detect complex task, generate plan ---
        plan = None
        if self._planner.should_plan(user_text, task_type) and tools_schema:
            tools_names = [t["function"]["name"] for t in tools_schema]
            try:
                plan_route = self.router.select_provider(
                    TaskType.REASONING,
                    prefer_light=False,
                    max_tier=1,
                )
                plan_provider = plan_route[0] if plan_route else provider
                plan_model = plan_route[1] if plan_route else model
                plan = await self._planner.create_plan(
                    user_text, plan_provider, plan_model, tools_names
                )
            except Exception as e:
                logger.warning(f"Plan generation failed: {e}")
            if plan:
                yield ("plan", json.dumps(plan.to_dict()))
                self.context.plan_context = plan.get_context_string()
                yield (
                    "activity_log",
                    json.dumps(
                        {
                            "event": "plan",
                            "steps": len(plan.steps),
                            "ts": datetime.now().isoformat(),
                        }
                    ),
                )

        # --- Parallel execution: detect and run independent sub-tasks ---
        if (
            not plan
            and tools_schema
            and self._planner.should_parallelize(user_text, task_type)
        ):
            try:
                from config import settings

                if settings.subagent_enabled:
                    plan_route = self.router.select_provider(
                        TaskType.REASONING,
                        prefer_light=False,
                        max_tier=1,
                    )
                    pp_provider = plan_route[0] if plan_route else provider
                    pp_model = plan_route[1] if plan_route else model
                    parallel_plan = await self._planner.create_parallel_plan(
                        user_text,
                        pp_provider,
                        pp_model,
                        [t["function"]["name"] for t in tools_schema],
                    )
                    if parallel_plan and parallel_plan.has_parallelism:
                        all_steps = [s for g in parallel_plan.groups for s in g.steps]
                        yield (
                            "activity_log",
                            json.dumps(
                                {
                                    "event": "delegation",
                                    "steps": [
                                        {
                                            "id": s.id,
                                            "complexity": s.complexity,
                                            "description": s.description[:80],
                                        }
                                        for s in all_steps
                                    ],
                                    "ts": datetime.now().isoformat(),
                                }
                            ),
                        )
                        async for event_type, data in self._run_parallel(
                            content,
                            parallel_plan,
                            provider,
                            model,
                            memory_context,
                            cancel_check,
                            streaming,
                        ):
                            yield (event_type, data)
                        return
            except Exception as e:
                logger.warning(
                    f"Parallel execution setup failed, falling back to sequential: {e}"
                )

        # --- Agentic Loop: iterative architect-worker for explicitly requested multi-agent tasks ---
        if not plan and self._planner.should_use_loop(user_text, task_type):
            try:
                from config import settings

                if settings.subagent_enabled:
                    async for event_type, data in self._run_agentic_loop(
                        user_text,
                        provider,
                        model,
                        memory_context,
                        cancel_check,
                        streaming,
                    ):
                        yield (event_type, data)
                    return
            except Exception as e:
                logger.warning(f"Agentic loop failed, falling back to sequential: {e}", exc_info=True)

        had_tool_calls = False
        auto_continues = 0
        tool_calls_log: list[str] = []
        _tool_call_cache: dict[str, str] = {}
        model_tiers = getattr(provider, "model_tiers", {})
        original_tier = model_tiers.get(model, 2)

        # --- Budget enforcement (once per message, not per round) ---
        try:
            from memory.budget import is_over_budget

            if await is_over_budget(provider.name):
                logger.warning(
                    f"Provider {provider.name} over budget, attempting re-route"
                )
                route = self.router.select_provider(
                    task_type, prefer_light=True, needs_tools=bool(tools_schema)
                )
                if route:
                    provider, model = route
                    if await is_over_budget(provider.name):
                        yield (
                            "error",
                            "All providers have exceeded their budget limits. Please adjust limits or try later.",
                        )
                        return
                else:
                    yield (
                        "error",
                        "All providers have exceeded their budget limits. Please adjust limits or try later.",
                    )
                    return
        except ImportError:
            pass

        # --- Agent loop ---
        plan_extra = len(plan.steps) * 3 if plan else 0
        max_rounds = min(MAX_TOOL_ROUNDS + plan_extra, 30)
        consecutive_tool_rounds = 0
        MAX_CONSECUTIVE_TOOL_ROUNDS = 5
        for round_num in range(max_rounds):
            if cancel_check and cancel_check():
                self.context.task_brief = ""
                self.context.plan_context = ""
                return

            if round_num > 0:
                new_route = self._maybe_reroute(
                    provider,
                    task_type,
                    prefer_light,
                    tools_schema,
                    max_tier=original_tier,
                )
                if new_route:
                    provider, model = new_route
                    self.context.task_brief = self._build_task_brief(
                        content, task_type, tool_calls_log
                    )
                    logger.info(
                        f"Re-routed to {provider.name}/{model} mid-loop (round {round_num}), task_brief set"
                    )

            messages = self.context.get_messages(memory_context)

            try:
                result, provider, model = await self._get_completion(
                    provider,
                    model,
                    messages,
                    tools_schema,
                    task_type,
                    prefer_light,
                    max_tier=original_tier,
                    cancel_check=cancel_check,
                )
            except asyncio.CancelledError:
                self.context.task_brief = ""
                self.context.plan_context = ""
                return
            except Exception as e:
                if self.hooks:
                    await self.hooks.fire(
                        HookEvent.ON_ERROR, {"error": str(e), "stage": "llm_completion"}
                    )
                yield (
                    "activity_log",
                    json.dumps(
                        {
                            "event": "error",
                            "provider": provider.name if provider else "unknown",
                            "error": str(e)[:200],
                            "ts": datetime.now().isoformat(),
                        }
                    ),
                )
                logger.error(f"LLM completion error: {e}")
                yield (
                    "error",
                    "All AI providers temporarily unavailable. Try again in a minute.",
                )
                return

            if result is None:
                tool_msgs = [m for m in self.context.messages[-10:] if m.role == "tool"]
                if tool_msgs:
                    partial = "Providers temporarily unavailable. Partial results:\n"
                    for m in tool_msgs:
                        content_str = (
                            m.content if isinstance(m.content, str) else str(m.content)
                        )
                        partial += f"- {content_str[:200]}\n"
                    yield ("error", partial)
                else:
                    yield (
                        "error",
                        "All AI providers temporarily unavailable. Try again in a minute.",
                    )
                return

            logger.info(
                f"LLM response: {result.provider}/{result.model}, content={len(result.content)}ch, tools={len(result.tool_calls)}"
            )
            logger.debug(
                f"stop_reason={'tool_calls' if result.tool_calls else 'end_turn'}, pending_tools={len(result.tool_calls)}"
            )

            # Guard: some OpenAI-compatible providers (e.g. Groq, Cerebras) return tool calls
            # as JSON text in content with empty tool_calls instead of using the function calling API.
            # Detect and convert to proper tool_calls so the loop continues correctly.
            if result.content and not result.tool_calls:
                stripped = result.content.strip()
                if stripped.startswith("["):
                    try:
                        parsed = json.loads(stripped)
                        if (
                            isinstance(parsed, list)
                            and parsed
                            and isinstance(parsed[0], dict)
                            and "name" in parsed[0]
                            and "type"
                            not in parsed[
                                0
                            ]  # avoid false-positive on valid JSON responses
                        ):
                            logger.warning(
                                f"Provider {result.provider}/{result.model} returned tool calls as JSON text "
                                f"instead of structured tool_calls. Converting. Content: {stripped[:200]}"
                            )
                            converted = []
                            for i, item in enumerate(parsed):
                                if "name" in item:
                                    raw_args = item.get(
                                        "arguments",
                                        item.get("input", item.get("parameters", {})),
                                    )
                                    converted.append(
                                        {
                                            "id": f"call_{item['name']}_{i}",
                                            "type": "function",
                                            "function": {
                                                "name": item["name"],
                                                "arguments": json.dumps(raw_args)
                                                if isinstance(raw_args, dict)
                                                else (raw_args or "{}"),
                                            },
                                        }
                                    )
                            if converted:
                                result = CompletionResult(
                                    content="",
                                    tool_calls=converted,
                                    provider=result.provider,
                                    model=result.model,
                                    input_tokens=result.input_tokens,
                                    output_tokens=result.output_tokens,
                                )
                    except (json.JSONDecodeError, KeyError, TypeError):
                        pass

            if not result.tool_calls:
                consecutive_tool_rounds = 0  # Reset: model produced text
                # Plan step advancement
                if (
                    plan
                    and plan.current_step
                    and plan.current_step.status == "in_progress"
                ):
                    plan.mark_current_complete(
                        result.content[:200] if result.content else ""
                    )
                    next_step = plan.advance()
                    if next_step:
                        yield ("plan_step", json.dumps(plan.to_dict()))
                        self.context.plan_context = plan.get_context_string()
                        self.context.add_message("assistant", result.content or "Done.")
                        step_msg = f"Step done. Now execute step {next_step.id}: {next_step.description}"
                        if next_step.tools_hint:
                            step_msg += (
                                f"\nUse tools: {', '.join(next_step.tools_hint)}"
                            )
                        self.context.add_message("user", step_msg)
                        auto_continues = 0
                        had_tool_calls = False
                        # Switch provider based on next step complexity
                        step_complexity = getattr(next_step, "complexity", "medium")
                        step_tier, step_light = complexity_to_routing(step_complexity)
                        step_route = self.router.select_provider(
                            task_type,
                            prefer_light=step_light,
                            max_tier=step_tier,
                            needs_tools=bool(tools_schema),
                        )
                        if step_route:
                            provider, model = step_route
                            logger.info(
                                f"Switched to {provider.name}/{model} for step {next_step.id} (complexity={step_complexity})"
                            )
                        if streaming:
                            yield ("chunk", result.content or "")
                        continue
                    else:
                        plan.status = "completed"
                        yield ("plan_complete", json.dumps(plan.to_dict()))
                        self.context.plan_context = ""

                # Auto-continue for intermediate acknowledgments (max 1 time, never if tools already used)
                if (
                    not had_tool_calls
                    and auto_continues < MAX_AUTO_CONTINUES
                    and self._is_intermediate_response(
                        result.content, task_type, bool(tools_schema)
                    )
                ):
                    first_tool = (
                        tools_schema[0]["function"]["name"]
                        if tools_schema
                        else "available tools"
                    )
                    inject_msg = (
                        f"You acknowledged the task but didn't act. "
                        f"Use {first_tool} now. Don't explain what you'll do — just do it."
                    )
                    logger.info(
                        f"Auto-continuing (round {round_num}): {result.content[:80]!r}"
                    )
                    self.context.add_message("assistant", result.content)
                    self.context.add_message("user", inject_msg)
                    auto_continues += 1
                    if streaming:
                        yield ("tool", "auto_continue")
                    continue

                # Tool forcing: model had tools but didn't use them — force retry
                if round_num == 1 and tools_schema:
                    force_prompt = self._should_force_tool_use(
                        content, result.content, True
                    )
                    if force_prompt:
                        logger.warning(
                            f"Tool forcing (round {round_num}): model didn't use tools, injecting: {force_prompt[:80]}"
                        )
                        self.context.add_message("assistant", result.content)
                        self.context.add_message("user", force_prompt)
                        if streaming:
                            yield ("tool", "auto_continue")
                        continue

                # Final response.
                # NOTE: do NOT re-call provider.stream() here. After tool rounds the context
                # contains tool_use blocks; calling stream() without tools fails for Anthropic
                # (API requires tools when tool_use is in history) and wastes an extra LLM call.
                # result.content from the complete() call above is the correct final answer.
                yield (
                    "activity_log",
                    json.dumps(
                        {
                            "event": "tokens",
                            "input": result.input_tokens,
                            "output": result.output_tokens,
                            "provider": result.provider or provider.name,
                            "model": result.model or model,
                            "ts": datetime.now().isoformat(),
                        }
                    ),
                )
                if streaming:
                    yield ("chunk", result.content)
                else:
                    yield ("text", result.content)
                full_response = result.content

                self.context.add_message("assistant", full_response)
                self.context.task_brief = ""
                self.context.plan_context = ""
                await self.context.maybe_summarize()
                await self.memory.auto_save(query, full_response)
                # Background memory extraction (fire-and-forget)
                if self._extractor:
                    asyncio.ensure_future(self._safe_extract(query, full_response))
                # Update relationship state
                if self.soul_engine:
                    asyncio.ensure_future(
                        self.soul_engine.update_relationship("message", {})
                    )
                if self.session_manager:
                    msg_count = self.session_manager.increment_messages()
                    asyncio.ensure_future(
                        self.session_manager.save_state(
                            {
                                "tools_used": list(
                                    self.session_manager.state.get("tools_used", [])
                                ),
                                "message_count": msg_count,
                                "plan_state": self.context.plan_context,
                            }
                        )
                    )
                # Track tool chains and task outcome for continuous learning
                if self.habit_tracker and tool_calls_log:
                    tool_names = [t.split("(")[0] for t in tool_calls_log]
                    asyncio.ensure_future(
                        self.habit_tracker.track_tool_chain(tool_names)
                    )
                    asyncio.ensure_future(
                        self.habit_tracker.track_task_outcome(
                            task_type=str(task_type.value) if task_type else "chat",
                            tools_used=tool_names,
                            success=not full_response.startswith("Error"),
                        )
                    )
                stats = self.get_session_stats()
                asyncio.ensure_future(
                    log_activity(
                        "session_end",
                        "Chat session ended",
                        {"provider": self._last_provider, "model": self._last_model},
                        tokens_used=stats.get("total_tokens", 0),
                    )
                )
                logger.info(
                    f"Session: {stats['total_tokens']} tokens across {stats['requests']} requests"
                )
                if self.hooks:
                    stats["elapsed"] = time.monotonic() - self._session_start_time
                    await self.hooks.fire(
                        HookEvent.SESSION_END,
                        {
                            "user_message": query,
                            "response": full_response,
                            "session_id": self._session_id,
                            "stats": stats,
                        },
                    )
                return

            # --- Tool calls: yield markers then execute in parallel ---
            had_tool_calls = True
            self.context.add_assistant_tool_calls(result.content, result.tool_calls)

            if streaming:
                for tc in result.tool_calls:
                    yield ("tool", tc["function"]["name"])
                    try:
                        args = json.loads(tc["function"].get("arguments", "{}") or "{}")
                        first_val = next(iter(args.values()), "") if args else ""
                        args_summary = (
                            f"{next(iter(args.keys()), '')}: {str(first_val)[:80]}"
                            if args
                            else ""
                        )
                    except Exception:
                        args_summary = ""
                    yield (
                        "activity_log",
                        json.dumps(
                            {
                                "event": "tool_start",
                                "tool": tc["function"]["name"],
                                "args_summary": args_summary,
                                "ts": datetime.now().isoformat(),
                            }
                        ),
                    )

            _tool_start_time = time.monotonic()
            tool_results = await self._execute_tool_calls(
                result.tool_calls, tool_calls_log, _tool_call_cache
            )
            _tool_duration_ms = round((time.monotonic() - _tool_start_time) * 1000)
            if streaming and tool_results:
                for _tid, _fname, _tres in tool_results:
                    summary = _tres[:500] if len(_tres) > 500 else _tres
                    yield (
                        "tool_result",
                        json.dumps(
                            {
                                "name": _fname,
                                "result": summary,
                                "is_error": _tres.startswith("Error"),
                                "is_dangerous": "DANGEROUS COMMAND DETECTED" in _tres,
                                "full_length": len(_tres),
                            }
                        ),
                    )
                    yield (
                        "activity_log",
                        json.dumps(
                            {
                                "event": "tool_end",
                                "tool": _fname,
                                "duration_ms": _tool_duration_ms,
                                "result_len": len(_tres),
                                "success": not _tres.startswith("Error"),
                                "ts": datetime.now().isoformat(),
                            }
                        ),
                    )
            if streaming:
                yield ("tool_done", "")

            # Synthesis forcing: after too many consecutive tool-only rounds, demand response
            consecutive_tool_rounds += 1
            if consecutive_tool_rounds >= MAX_CONSECUTIVE_TOOL_ROUNDS:
                synthesis_msg = (
                    "STOP calling tools. You have gathered enough data over "
                    f"{consecutive_tool_rounds} rounds. NOW respond to the user with your "
                    "findings. Synthesize everything you read into a clear, complete answer."
                )
                self.context.add_message("user", synthesis_msg)
                logger.warning(
                    f"Synthesis forcing after {consecutive_tool_rounds} consecutive tool rounds"
                )
                consecutive_tool_rounds = 0

            # Self-correction: detect tool errors, inject reflection hint
            correction_hint = self._check_tool_errors(tool_calls_log)
            if correction_hint:
                self.context.add_message("user", correction_hint)
                logger.info(
                    f"Self-correction #{self._correction_count}: injected reflection hint"
                )

        # Max rounds reached
        fallback_msg = "Reached maximum tool call rounds. Here's what I found so far."
        self.context.add_message("assistant", fallback_msg)
        self.context.task_brief = ""
        self.context.plan_context = ""
        await self.context.maybe_summarize()
        await self.memory.auto_save(query, fallback_msg)
        stats = self.get_session_stats()
        logger.info(
            f"Session: {stats['total_tokens']} tokens across {stats['requests']} requests"
        )
        if self.hooks:
            stats["elapsed"] = time.monotonic() - self._session_start_time
            await self.hooks.fire(
                HookEvent.SESSION_END,
                {
                    "user_message": query,
                    "response": fallback_msg,
                    "session_id": self._session_id,
                    "stats": stats,
                },
            )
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
        synthesis = ResultAggregator.build_synthesis_prompt(parallel_plan.task, results)

        query = content if isinstance(content, str) else "multimodal message"

        base_messages = self.context.get_messages(memory_context)
        synthesis_messages = base_messages + [{"role": "user", "content": synthesis}]

        synth_route = self.router.select_provider(
            TaskType.REASONING,
            prefer_light=False,
            max_tier=1,
        )
        if synth_route:
            synth_provider, synth_model = synth_route
        else:
            synth_provider, synth_model = provider, model

        if streaming and synth_provider.supports_streaming:
            accumulated = []
            try:
                async for chunk in synth_provider.stream(
                    synthesis_messages, synth_model
                ):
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
                    synth_provider,
                    synth_model,
                    synthesis_messages,
                    [],
                    TaskType.REASONING,
                    prefer_light=False,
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
        if self.hooks:
            stats["elapsed"] = time.monotonic() - self._session_start_time
            await self.hooks.fire(
                HookEvent.SESSION_END,
                {
                    "user_message": content
                    if isinstance(content, str)
                    else "multimodal",
                    "response": full_response,
                    "session_id": self._session_id,
                    "stats": stats,
                },
            )

    # --- Agentic Loop execution ---

    async def _run_agentic_loop(
        self,
        user_text: str,
        provider,
        model: str,
        memory_context: str,
        cancel_check: Callable[[], bool] | None = None,
        streaming: bool = False,
    ) -> AsyncGenerator[tuple[str, str], None]:
        """Run iterative architect-worker AgenticLoop, then stream final answer."""
        from config import settings
        from core.subagent import _PERSONAS

        available_personas = list(_PERSONAS.keys())

        event_queue: asyncio.Queue = asyncio.Queue()

        def on_event(event: dict):
            event_queue.put_nowait(event)

        loop = AgenticLoop(
            router=self.router,
            tool_registry=self.tools,
            max_rounds=getattr(settings, "agentic_loop_max_rounds", 6),
            max_concurrent=settings.subagent_max_concurrent,
            timeout=settings.subagent_timeout,
            on_event=on_event,
        )

        loop_task = asyncio.create_task(loop.run(user_text, available_personas))

        while not loop_task.done():
            try:
                event = await asyncio.wait_for(event_queue.get(), timeout=0.5)
                yield ("subagent_event", json.dumps(event))
            except asyncio.TimeoutError:
                pass
            if cancel_check and cancel_check():
                loop_task.cancel()
                return

        while not event_queue.empty():
            event = event_queue.get_nowait()
            yield ("subagent_event", json.dumps(event))

        try:
            loop_result = loop_task.result()
        except (Exception, asyncio.CancelledError) as e:
            logger.error(f"Agentic loop task failed: {e}", exc_info=True)
            yield ("error", f"Agentic loop failed: {e}")
            return

        final_answer = loop_result.final_answer

        if streaming and provider.supports_streaming:
            accumulated = []
            try:
                synthesis_messages = self.context.get_messages(memory_context) + [
                    {
                        "role": "user",
                        "content": (
                            f"Agentic loop completed in {len(loop_result.rounds)} rounds. "
                            f"Final result:\n\n{final_answer}"
                        ),
                    }
                ]
                synth_route = self.router.select_provider(
                    TaskType.REASONING, prefer_light=False, max_tier=1
                )
                synth_provider, synth_model = (
                    (synth_route[0], synth_route[1])
                    if synth_route
                    else (provider, model)
                )
                async for chunk in synth_provider.stream(
                    synthesis_messages, synth_model
                ):
                    if cancel_check and cancel_check():
                        break
                    accumulated.append(chunk)
                    yield ("chunk", chunk)
                final_answer = "".join(accumulated) or final_answer
            except Exception:
                yield ("text", final_answer)
        else:
            yield ("text", final_answer)

        self.context.add_message("assistant", final_answer)
        self.context.task_brief = ""
        self.context.plan_context = ""
        await self.context.maybe_summarize()
        await self.memory.auto_save(user_text, final_answer)

        logger.info(
            f"Agentic loop: {len(loop_result.rounds)} rounds, "
            f"{loop_result.total_tokens} tokens, status={loop_result.status}"
        )

    # --- Public API: thin wrappers over _agent_loop ---

    async def process_message(
        self, content: str | list, force_light: bool | None = None
    ) -> str:
        """Process a user message through the full agent loop. Returns the final text response."""
        await asyncio.wait_for(self._lock.acquire(), timeout=120)
        try:
            result = ""
            async for event_type, data in self._agent_loop(
                content, force_light=force_light
            ):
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
                content,
                force_light=force_light,
                cancel_check=cancel_check,
                streaming=True,
            ):
                if event_type == "tool":
                    yield TOOL_MARKER.format(name=data)
                elif event_type == "activity_log":
                    yield ACTIVITY_MARKER.format(data=data)
                elif event_type in (
                    "plan",
                    "plan_step",
                    "plan_complete",
                    "parallel_plan",
                    "parallel_plan_complete",
                    "subagent_event",
                    "tool_done",
                    "tool_result",
                ):
                    yield f"\ue000{event_type.upper()}:{data}\ue000"
                elif event_type in ("text", "chunk", "skill"):
                    yield data
                elif event_type == "error":
                    yield f"\ue000ERROR:{data}\ue000"
        finally:
            self._lock.release()
