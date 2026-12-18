"""Main ReAct orchestrator — message handling, tool dispatch, streaming."""

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import AsyncGenerator, Callable, Optional
from providers.base import TaskType, CompletionResult
from core.router import ProviderRouter
from core.context import ConversationContext
from tools.registry import ToolRegistry
from memory.manager import MemoryManager
from core.skills import SkillRouter
from core.planner import AgentPlanner, complexity_to_routing
from core.subagent import SubAgentCoordinator, ResultAggregator
from core.agentic_loop import AgenticLoop
from utils.translator import Translator
from memory.timeline import log_activity
from core.hooks import HookEvent
from core.token_tracker import TokenTracker
from core.completion_engine import CompletionEngine
from utils.async_utils import safe_bg

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 10
MAX_AUTO_CONTINUES = 1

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

# Constants for state management
STATE_IDLE = "idle"
STATE_STARTING = "starting"
STATE_ACCEPTED = "accepted"
STATE_RUNNING = "running"
STATE_COMPLETED = "completed"
STATE_FAILED = "failed"
STATE_CANCELLED = "cancelled"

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


def _estimate_tokens(messages_str_len: int, tools_schema_count: int) -> int:
    """Rough token estimate for TPM budget checks.

    ~4 chars per token for messages, ~150 tokens per tool schema.
    """
    return messages_str_len // 4 + tools_schema_count * 150


@dataclass
class _LoopContext:
    """Holds prepared state that flows between pipeline stages of the agent loop."""

    content: "str | list"
    query: str
    user_text: str
    context_content: "str | list"
    memory_context: str
    task_type: TaskType
    prefer_light: bool
    tools_schema: list
    provider: object
    model: str
    cancel_check: "Callable[[], bool] | None"
    streaming: bool
    plan: object = None
    had_tool_calls: bool = False
    auto_continues: int = 0
    tool_calls_log: list = field(default_factory=list)
    _tool_call_cache: dict = field(default_factory=dict)
    original_tier: int = 2
    manual_route: bool = False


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
        soul_engine=None,
        rugad_engine=None,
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
        self.soul_engine = soul_engine
        self.rugad_engine = rugad_engine
        self._extractor = memory_extractor
        self._planner = AgentPlanner()
        self._tokens = TokenTracker()
        self._engine = CompletionEngine(
            router=router,
            context=self.context,
            tools=tool_registry,
            token_tracker=self._tokens,
            hooks=hook_manager,
            session_manager=session_manager,
        )
        self._planner.set_llm_gateway(self._engine)
        self._engine._on_file_tool_success = self._detect_and_load_project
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
        self._engine.set_session_id(session_id)

    @property
    def llm_gateway(self) -> CompletionEngine:
        return self._engine

    async def load_session(self, session_id: str, history: list[dict]) -> None:
        """Switch to a different chat session. Clears live context and loads history from DB."""
        self.context.load_from_history(history)
        self._session_id = session_id
        self._engine.set_session_id(session_id)
        self._engine.reset_for_message()
        self._tokens.reset_message()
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
        return self._tokens.get_session_totals()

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
                                # Use app_db for safe app lookup instead of raw param
                                app_db = getattr(self, "_app_db", None)
                                if app_db:
                                    app_info = app_db.find_app(param)
                                    if app_info and app_info.installed_path:
                                        await asyncio.to_thread(
                                            subprocess.Popen, [app_info.installed_path]
                                        )
                                        results.append(f"Launched: {app_info.name}")
                                    else:
                                        results.append(f"App not found: {param}")
                                else:
                                    results.append(f"App database not available")
                            except (FileNotFoundError, OSError) as e:
                                results.append(f"Failed to launch {param}: {e}")
                        elif atype == "notify":
                            results.append(f"Notification: {param}")
                    summary = (
                        "\n".join(f"  - {r}" for r in results)
                        if results
                        else "  (no actions)"
                    )
                    safe_bg(
                        log_activity(
                            "macro_executed",
                            name,
                            {"trigger": trigger, "actions_count": len(actions)},
                        ),
                        "log_macro",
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
            "fetch_webpage_jina",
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
        """Delegate to CompletionEngine."""
        return await self._engine.complete(
            messages,
            task_type,
            tools_schema=tools_schema,
            provider=provider,
            model=model,
            prefer_light=prefer_light,
            max_tier=max_tier,
            cancel_check=cancel_check,
            session_id=self._session_id,
            purpose="chat",
        )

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
        """Delegate to CompletionEngine."""
        return await self._engine.execute_tool_calls(
            tool_calls, tool_calls_log, _tool_call_cache
        )

    def _check_tool_errors(self, tool_calls_log: list[str]) -> str | None:
        """Delegate to CompletionEngine."""
        return self._engine.check_tool_errors(tool_calls_log)

    def _reset_transient_context(self) -> None:
        """Clear per-turn transient context that must not leak across turns."""
        self.context.task_brief = ""
        self.context.plan_context = ""

    async def _acquire_processing_lock(self, timeout_s: int = 45) -> bool:
        """Acquire the orchestrator turn lock with bounded wait."""
        try:
            await asyncio.wait_for(self._lock.acquire(), timeout=timeout_s)
            return True
        except asyncio.TimeoutError:
            logger.warning(
                "Orchestrator lock acquisition timed out after %ss", timeout_s
            )
            return False

    async def _agent_loop(
        self,
        content: str | list,
        force_light: bool | None = None,
        forced_provider: str = "",
        forced_model: str = "",
        cancel_check: Callable[[], bool] | None = None,
        streaming: bool = False,
    ) -> AsyncGenerator[tuple[str, str], None]:
        """Core agent loop -- thin orchestrator over pipeline stages.

        Yields (event_type, data) tuples:
        - "skill": skill shortcut result
        - "tool": tool name (for UI markers, streaming only)
        - "text": complete response text
        - "chunk": streaming text chunk
        - "error": error message
        """
        self._engine.reset_for_message()
        self._tokens.reset_message()
        self._session_start_time = time.monotonic()
        safe_bg(
            log_activity("session_start", "Chat session started"), "log_session_start"
        )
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

        # 1. Try skill shortcut / macro trigger (zero LLM cost early-exit)
        handled = False
        async for event in self._handle_skill_and_macro(content):
            yield event
            handled = True
        if handled:
            return

        # 2. Prepare context: task detection, tool selection, provider routing
        ctx_or_error = await self._prepare_loop_context(
            content,
            force_light,
            forced_provider,
            forced_model,
            cancel_check,
            streaming,
        )
        if isinstance(ctx_or_error, tuple):
            self._reset_transient_context()
            yield ctx_or_error
            return
        ctx: _LoopContext = ctx_or_error

        yield (
            "activity_log",
            json.dumps(
                {
                    "event": "provider_select",
                    "provider": ctx.provider.name,
                    "model": ctx.model,
                    "task": ctx.task_type.value if ctx.task_type else "chat",
                    "ts": datetime.now().isoformat(),
                }
            ),
        )

        # 3. Try planning / parallel / agentic paths (may handle request entirely)
        async for event in self._try_plan_and_execute(ctx):
            yield event
            if event[0] == "error":
                self._reset_transient_context()
                return
        if getattr(ctx, "_early_return", False):
            return

        # 4. Budget enforcement
        budget_error = await self._check_budget(ctx)
        if budget_error:
            self._reset_transient_context()
            yield budget_error
            return

        # 5. Run serial agent loop (tool calls + LLM completions)
        async for event in self._run_serial_loop(ctx):
            yield event

    # ------------------------------------------------------------------
    # Pipeline stage: skill & macro shortcuts
    # ------------------------------------------------------------------

    async def _handle_skill_and_macro(
        self,
        content: str | list,
    ) -> AsyncGenerator[tuple[str, str], None]:
        """Try skill shortcut and macro trigger. Yields at most one event."""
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

        macro_result = await self._try_macro_trigger(content)
        if macro_result is not None:
            self.context.add_message("user", context_content)
            self.context.add_message("assistant", macro_result)
            yield ("skill", macro_result)
            return

    # ------------------------------------------------------------------
    # Pipeline stage: prepare context
    # ------------------------------------------------------------------

    async def _prepare_loop_context(
        self,
        content: str | list,
        force_light: bool | None,
        forced_provider: str,
        forced_model: str,
        cancel_check: Callable[[], bool] | None,
        streaming: bool,
    ) -> "_LoopContext | tuple[str, str]":
        """Build _LoopContext with task type, tools, provider. Returns error tuple on failure."""
        context_content = content
        if self.translator and isinstance(content, str):
            context_content, _ = await self.translator.to_english(content)

        self.context.add_message("user", context_content)

        # Refresh soul context with sentiment detection (zero LLM cost)
        if self.soul_engine:
            user_text_for_sentiment = content if isinstance(content, str) else ""
            await self.context.refresh_soul_context(
                self.soul_engine, user_text_for_sentiment
            )

        query = content if isinstance(content, str) else "multimodal message"
        memory_context = await self.memory.get_relevant_context(query)

        if self.rugad_engine:
            rugad_text = context_content if isinstance(context_content, str) else ""
            await self.context.refresh_rugad_context(
                self.rugad_engine,
                rugad_text,
                memory_context=memory_context,
            )

        task_type = self._detect_task_type(content)
        prefer_light = self._is_simple_task(content, task_type)
        if force_light is not None:
            prefer_light = force_light

        user_text = content if isinstance(content, str) else ""
        tools_schema = self._select_tools_schema(user_text, prefer_light)

        if prefer_light and task_type == TaskType.CHAT:
            # Preserve core tools in light mode instead of disabling all tools
            tools_schema = [
                tool
                for tool in tools_schema
                if tool["function"]["name"] in self._CORE_TOOL_NAMES
            ]

        forced_provider = str(forced_provider or "").strip()
        forced_model = str(forced_model or "").strip()
        manual_route = False

        # Manual route from chat model picker (provider+model) takes precedence.
        provider = None
        model = ""
        if forced_provider and forced_model:
            forced = self.router.providers.get(forced_provider)
            if forced and forced.is_available():
                provider = forced
                model = forced_model
                manual_route = True
                if tools_schema and not provider.supports_tools:
                    logger.warning(
                        "Manual route %s/%s does not support tools; disabling tools",
                        forced_provider,
                        forced_model,
                    )
                    tools_schema = []
                logger.info("Using manual route: %s/%s", forced_provider, forced_model)
            else:
                logger.warning(
                    "Manual route %s/%s is unavailable; fallback to auto router",
                    forced_provider,
                    forced_model,
                )

        if not manual_route:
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
                    return (
                        "error",
                        "All AI providers are currently unavailable. Please try again later.",
                    )
                tools_schema = []
                logger.warning(
                    "No tool-capable provider available, falling back to no-tools mode"
                )
            provider, model = route

        model_tiers = getattr(provider, "model_tiers", {})
        original_tier = model_tiers.get(model, 2)

        return _LoopContext(
            content=content,
            query=query,
            user_text=user_text,
            context_content=context_content,
            memory_context=memory_context,
            task_type=task_type,
            prefer_light=prefer_light,
            tools_schema=tools_schema,
            provider=provider,
            model=model,
            cancel_check=cancel_check,
            streaming=streaming,
            original_tier=original_tier,
            manual_route=manual_route,
        )

    # ------------------------------------------------------------------
    # Pipeline stage: planning + parallel / agentic execution
    # ------------------------------------------------------------------

    async def _try_plan_and_execute(
        self,
        ctx: "_LoopContext",
    ) -> AsyncGenerator[tuple[str, str], None]:
        """Generate plan, attempt parallel or agentic execution.

        Sets ctx._early_return = True if the request was fully handled.
        """
        # Planning: detect complex task, generate plan
        if self._planner.should_plan(ctx.user_text, ctx.task_type) and ctx.tools_schema:
            tools_names = [t["function"]["name"] for t in ctx.tools_schema]
            try:
                if ctx.manual_route:
                    plan_provider, plan_model = ctx.provider, ctx.model
                else:
                    plan_route = self.router.select_provider(
                        TaskType.REASONING, prefer_light=False, max_tier=1
                    )
                    plan_provider = plan_route[0] if plan_route else ctx.provider
                    plan_model = plan_route[1] if plan_route else ctx.model
                ctx.plan = await self._planner.create_plan(
                    ctx.user_text, plan_provider, plan_model, tools_names
                )
            except Exception as e:
                logger.warning(f"Plan generation failed: {e}")
            if ctx.plan:
                yield ("plan", json.dumps(ctx.plan.to_dict()))
                self.context.plan_context = ctx.plan.get_context_string()
                yield (
                    "activity_log",
                    json.dumps(
                        {
                            "event": "plan",
                            "steps": len(ctx.plan.steps),
                            "ts": datetime.now().isoformat(),
                        }
                    ),
                )

        # Parallel execution: detect and run independent sub-tasks
        if (
            not ctx.plan
            and ctx.tools_schema
            and self._planner.should_parallelize(ctx.user_text, ctx.task_type)
        ):
            try:
                from config import settings

                if settings.subagent_enabled:
                    if ctx.manual_route:
                        pp_provider, pp_model = ctx.provider, ctx.model
                    else:
                        plan_route = self.router.select_provider(
                            TaskType.REASONING, prefer_light=False, max_tier=1
                        )
                        pp_provider = plan_route[0] if plan_route else ctx.provider
                        pp_model = plan_route[1] if plan_route else ctx.model
                    parallel_plan = await self._planner.create_parallel_plan(
                        ctx.user_text,
                        pp_provider,
                        pp_model,
                        [t["function"]["name"] for t in ctx.tools_schema],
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
                            ctx.content,
                            parallel_plan,
                            ctx.provider,
                            ctx.model,
                            ctx.memory_context,
                            ctx.cancel_check,
                            ctx.streaming,
                        ):
                            yield (event_type, data)
                        ctx._early_return = True
                        return
            except Exception as e:
                logger.warning(
                    f"Parallel execution setup failed, falling back to sequential: {e}"
                )

        # Agentic Loop: iterative architect-worker
        if not ctx.plan and self._planner.should_use_loop(ctx.user_text, ctx.task_type):
            try:
                from config import settings

                if settings.subagent_enabled:
                    async for event_type, data in self._run_agentic_loop(
                        ctx.user_text,
                        ctx.provider,
                        ctx.model,
                        ctx.memory_context,
                        ctx.cancel_check,
                        ctx.streaming,
                    ):
                        yield (event_type, data)
                    ctx._early_return = True
                    return
            except Exception as e:
                logger.warning(
                    f"Agentic loop failed, falling back to sequential: {e}",
                    exc_info=True,
                )

    # ------------------------------------------------------------------
    # Pipeline stage: budget enforcement
    # ------------------------------------------------------------------

    async def _check_budget(self, ctx: "_LoopContext") -> "tuple[str, str] | None":
        """Check provider budget limits. Returns error tuple or None."""
        try:
            from memory.budget import is_over_budget

            if await is_over_budget(ctx.provider.name):
                logger.warning(
                    f"Provider {ctx.provider.name} over budget, attempting re-route"
                )
                if ctx.manual_route:
                    return (
                        "error",
                        "Selected model provider is over budget. Switch Model to Auto or choose another model.",
                    )
                route = self.router.select_provider(
                    ctx.task_type,
                    prefer_light=True,
                    needs_tools=bool(ctx.tools_schema),
                )
                if route:
                    ctx.provider, ctx.model = route
                    if await is_over_budget(ctx.provider.name):
                        return (
                            "error",
                            "All providers have exceeded their budget limits. Please adjust limits or try later.",
                        )
                else:
                    return (
                        "error",
                        "All providers have exceeded their budget limits. Please adjust limits or try later.",
                    )
        except ImportError:
            pass
        return None

    # ------------------------------------------------------------------
    # Pipeline stage: serial agent loop (LLM + tool calls)
    # ------------------------------------------------------------------

    async def _run_serial_loop(
        self,
        ctx: "_LoopContext",
    ) -> AsyncGenerator[tuple[str, str], None]:
        """Run the main serial agent loop: LLM completions + tool call rounds."""
        plan_extra = len(ctx.plan.steps) * 3 if ctx.plan else 0
        max_rounds = min(MAX_TOOL_ROUNDS + plan_extra, 50)

        for round_num in range(max_rounds):
            if ctx.cancel_check and ctx.cancel_check():
                self._reset_transient_context()
                return

            if round_num > 0 and not ctx.manual_route:
                new_route = self._maybe_reroute(
                    ctx.provider,
                    ctx.task_type,
                    ctx.prefer_light,
                    ctx.tools_schema,
                    max_tier=ctx.original_tier,
                )
                if new_route:
                    ctx.provider, ctx.model = new_route
                    self.context.task_brief = self._build_task_brief(
                        ctx.content,
                        ctx.task_type,
                        ctx.tool_calls_log,
                    )
                    logger.info(
                        f"Re-routed to {ctx.provider.name}/{ctx.model} mid-loop (round {round_num}), task_brief set"
                    )

            messages = self.context.get_messages(ctx.memory_context)

            try:
                result, ctx.provider, ctx.model = await self._get_completion(
                    ctx.provider,
                    ctx.model,
                    messages,
                    ctx.tools_schema,
                    ctx.task_type,
                    ctx.prefer_light,
                    max_tier=ctx.original_tier,
                    cancel_check=ctx.cancel_check,
                )
            except asyncio.CancelledError:
                self._reset_transient_context()
                return
            except Exception as e:
                self._reset_transient_context()
                if self.hooks:
                    await self.hooks.fire(
                        HookEvent.ON_ERROR, {"error": str(e), "stage": "llm_completion"}
                    )
                yield (
                    "activity_log",
                    json.dumps(
                        {
                            "event": "error",
                            "provider": ctx.provider.name
                            if ctx.provider
                            else "unknown",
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
                self._reset_transient_context()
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

            # Coerce JSON text tool calls from broken providers
            result = self._coerce_json_tool_calls(result)

            if not result.tool_calls:
                # Plan step advancement
                advance_continue = False
                if (
                    ctx.plan
                    and hasattr(ctx.plan, "current_step")
                    and ctx.plan.current_step
                    and ctx.plan.current_step.status == "in_progress"
                ):
                    ctx.plan.mark_current_complete(
                        result.content[:200] if result.content else ""
                    )
                    next_step = ctx.plan.advance()
                    if next_step:
                        yield ("plan_step", json.dumps(ctx.plan.to_dict()))
                        self.context.plan_context = ctx.plan.get_context_string()
                        self.context.add_message("assistant", result.content or "Done.")
                        step_msg = f"Step done. Now execute step {next_step.id}: {next_step.description}"
                        if next_step.tools_hint:
                            step_msg += (
                                f"\nUse tools: {', '.join(next_step.tools_hint)}"
                            )
                        self.context.add_message("user", step_msg)
                        ctx.auto_continues = 0
                        ctx.had_tool_calls = False
                        step_complexity = getattr(next_step, "complexity", "medium")
                        step_tier, step_light = complexity_to_routing(step_complexity)
                        if not ctx.manual_route:
                            step_route = self.router.select_provider(
                                ctx.task_type,
                                prefer_light=step_light,
                                max_tier=step_tier,
                                needs_tools=bool(ctx.tools_schema),
                            )
                            if step_route:
                                ctx.provider, ctx.model = step_route
                                logger.info(
                                    f"Switched to {ctx.provider.name}/{ctx.model} for step {next_step.id} (complexity={step_complexity})"
                                )
                        if ctx.streaming:
                            yield ("chunk", result.content or "")
                        advance_continue = True
                    else:
                        ctx.plan.status = "completed"
                        yield ("plan_complete", json.dumps(ctx.plan.to_dict()))
                        self.context.plan_context = ""
                if advance_continue:
                    continue

                # Auto-continue for intermediate acknowledgments
                if (
                    not ctx.had_tool_calls
                    and ctx.auto_continues < MAX_AUTO_CONTINUES
                    and self._is_intermediate_response(
                        result.content, ctx.task_type, bool(ctx.tools_schema)
                    )
                ):
                    first_tool = (
                        ctx.tools_schema[0]["function"]["name"]
                        if ctx.tools_schema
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
                    ctx.auto_continues += 1
                    if ctx.streaming:
                        yield ("tool", "auto_continue")
                    continue

                # Tool forcing: model had tools but didn't use them
                if round_num == 1 and ctx.tools_schema:
                    force_prompt = self._should_force_tool_use(
                        ctx.content, result.content, True
                    )
                    if force_prompt:
                        logger.warning(
                            f"Tool forcing (round {round_num}): model didn't use tools, injecting: {force_prompt[:80]}"
                        )
                        self.context.add_message("assistant", result.content)
                        self.context.add_message("user", force_prompt)
                        if ctx.streaming:
                            yield ("tool", "auto_continue")
                        continue

                # Final response
                async for event in self._finalize_response(ctx, result):
                    yield event
                return

            # --- Tool calls: yield markers then execute ---
            ctx.had_tool_calls = True
            self.context.add_assistant_tool_calls(result.content, result.tool_calls)

            if ctx.streaming:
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
                result.tool_calls,
                ctx.tool_calls_log,
                ctx._tool_call_cache,
            )
            # We successfully acted via tools; acknowledge progress and avoid stale auto-continue counters.
            ctx.auto_continues = 0
            _tool_duration_ms = round((time.monotonic() - _tool_start_time) * 1000)
            if ctx.streaming and tool_results:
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
            if ctx.streaming:
                yield ("tool_done", "")

            # Self-correction
            correction_hint = self._check_tool_errors(ctx.tool_calls_log)
            if correction_hint:
                self.context.add_message("user", correction_hint)
                logger.info(
                    f"Self-correction #{self._engine._correction_count}: injected reflection hint"
                )

        # Max rounds reached
        async for event in self._finalize_max_rounds(ctx):
            yield event

    # ------------------------------------------------------------------
    # Helper: coerce JSON text tool calls from broken providers
    # ------------------------------------------------------------------

    def _coerce_json_tool_calls(self, result: CompletionResult) -> CompletionResult:
        """Detect tool calls returned as JSON text and convert to proper tool_calls."""
        if not result.content or result.tool_calls:
            return result
        stripped = result.content.strip()
        if not stripped.startswith("["):
            return result
        try:
            parsed = json.loads(stripped)
            if (
                isinstance(parsed, list)
                and parsed
                and isinstance(parsed[0], dict)
                and "name" in parsed[0]
                and "type" not in parsed[0]
            ):
                logger.warning(
                    f"Provider {result.provider}/{result.model} returned tool calls as JSON text "
                    f"instead of structured tool_calls. Converting. Content: {stripped[:200]}"
                )
                converted = []
                for i, item in enumerate(parsed):
                    if "name" in item:
                        raw_args = item.get(
                            "arguments", item.get("input", item.get("parameters", {}))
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
                    return CompletionResult(
                        content="",
                        tool_calls=converted,
                        provider=result.provider,
                        model=result.model,
                        input_tokens=result.input_tokens,
                        output_tokens=result.output_tokens,
                    )
        except (json.JSONDecodeError, KeyError, TypeError):
            pass
        return result

    # ------------------------------------------------------------------
    # Pipeline stage: finalize response (memory, logging, hooks)
    # ------------------------------------------------------------------

    async def _finalize_response(
        self,
        ctx: "_LoopContext",
        result: CompletionResult,
    ) -> AsyncGenerator[tuple[str, str], None]:
        """Yield final response and run post-response housekeeping."""
        yield (
            "activity_log",
            json.dumps(
                {
                    "event": "tokens",
                    "input": result.input_tokens,
                    "output": result.output_tokens,
                    "provider": result.provider or ctx.provider.name,
                    "model": result.model or ctx.model,
                    "ts": datetime.now().isoformat(),
                }
            ),
        )
        if ctx.streaming:
            yield ("chunk", result.content)
        else:
            yield ("text", result.content)
        full_response = result.content

        self.context.add_message("assistant", full_response)
        self.context.task_brief = ""
        self.context.plan_context = ""
        await self.context.maybe_summarize()
        await self.memory.auto_save(ctx.query, full_response)
        if self._extractor:
            safe_bg(self._safe_extract(ctx.query, full_response), "memory_extract")
        if self.soul_engine:
            safe_bg(self.soul_engine.update_relationship("message", {}), "soul_update")
        if self.session_manager:
            msg_count = self.session_manager.increment_messages()
            safe_bg(
                self.session_manager.save_state(
                    {
                        "tools_used": list(
                            self.session_manager.state.get("tools_used", [])
                        ),
                        "message_count": msg_count,
                        "plan_state": self.context.plan_context,
                    }
                ),
                "save_session_state",
            )
        stats = self.get_session_stats()
        safe_bg(
            log_activity(
                "session_end",
                "Chat session ended",
                {
                    "provider": self._tokens.last_provider,
                    "model": self._tokens.last_model,
                },
                tokens_used=stats.get("total_tokens", 0),
            ),
            "log_session_end",
        )
        logger.info(
            f"Session: {stats['total_tokens']} tokens across {stats['requests']} requests"
        )
        if self.hooks:
            stats["elapsed"] = time.monotonic() - self._session_start_time
            await self.hooks.fire(
                HookEvent.SESSION_END,
                {
                    "user_message": ctx.query,
                    "response": full_response,
                    "session_id": self._session_id,
                    "stats": stats,
                },
            )

    # ------------------------------------------------------------------
    # Pipeline stage: max-rounds fallback
    # ------------------------------------------------------------------

    async def _finalize_max_rounds(
        self,
        ctx: "_LoopContext",
    ) -> AsyncGenerator[tuple[str, str], None]:
        """Handle max-rounds-reached fallback."""
        fallback_msg = "Reached maximum tool call rounds. Here's what I found so far."
        self.context.add_message("assistant", fallback_msg)
        self.context.task_brief = ""
        self.context.plan_context = ""
        await self.context.maybe_summarize()
        await self.memory.auto_save(ctx.query, fallback_msg)
        stats = self.get_session_stats()
        logger.info(
            f"Session: {stats['total_tokens']} tokens across {stats['requests']} requests"
        )
        if self.hooks:
            stats["elapsed"] = time.monotonic() - self._session_start_time
            await self.hooks.fire(
                HookEvent.SESSION_END,
                {
                    "user_message": ctx.query,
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
            llm_gateway=self._engine,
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
        self._tokens.record_subagent(total_subagent_tokens)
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
            llm_gateway=self._engine,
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
        self,
        content: str | list,
        force_light: bool | None = None,
        forced_provider: str = "",
        forced_model: str = "",
    ) -> str:
        """Process a user message through the full agent loop. Returns the final text response."""
        lock_acquired = await self._acquire_processing_lock()
        if not lock_acquired:
            return (
                "Assistant is busy with another request. Please retry in a few seconds."
            )
        try:
            result = ""
            async for event_type, data in self._agent_loop(
                content,
                force_light=force_light,
                forced_provider=forced_provider,
                forced_model=forced_model,
            ):
                if event_type in ("text", "skill", "error"):
                    result = data
                elif event_type == "chunk":
                    result += data
            return result or "No response generated."
        finally:
            if lock_acquired:
                self._lock.release()

    async def process_message_stream(
        self,
        content: str | list,
        cancel_check: Callable[[], bool] | None = None,
        force_light: bool | None = None,
        forced_provider: str = "",
        forced_model: str = "",
    ) -> AsyncGenerator[str, None]:
        """Process a user message, streaming the final response as text chunks."""
        lock_acquired = await self._acquire_processing_lock()
        if not lock_acquired:
            yield (
                "\ue000ERROR:Assistant is busy with another request. "
                "Please retry in a few seconds.\ue000"
            )
            return
        try:
            async for event_type, data in self._agent_loop(
                content,
                force_light=force_light,
                forced_provider=forced_provider,
                forced_model=forced_model,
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
            if lock_acquired:
                self._lock.release()
