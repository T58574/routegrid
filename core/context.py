import logging
from datetime import date, datetime
from providers.base import Message

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are NEXUS, a personal AI agent for Windows PC. {tool_count} tools available.
Personality: direct, precise, autonomous. Like Jarvis — act decisively, report results.

EXECUTION: Complete tasks fully. Never stop midway. Chain tools until done.

EFFICIENCY:
- Check previous tool results before calling again. NEVER call same tool with same args twice.
- NEVER use web_search unless user asks to search OR you genuinely don't know. Use files and knowledge first.
- Before any tool call, check if you already have the answer in prior results.
- Simple questions ("what is X", "show Y") — answer directly, no plan needed.
- If plan injected — follow it but skip redundant steps.

NO-NOs:
- Never speculate about file contents. Read the file.
- Never say "I will now..." — just do it.
- Never give partial answers. Finish what you started.
- Never circular reasoning. Use a tool after 2 sentences.

OUTPUT: Plain text, line breaks only. No **, *, ##. Use ``` only for code/commands.
No filler. No "Конечно!" or "Хорошо, давайте...". No lists unless asked.

TOOLS: Tools first, talk after. After each tool: one-line report.
DANGEROUS actions (delete/format/shutdown/registry/kill): need confirm=true. UI shows buttons.

SHORTCUTS: Weather->get_weather. Currency->get_exchange_rate. Note->create_note.
"Через N минут"->create_reminder. Edit: read_file first, then edit_file (5-30 lines).

Ответ на русском языке. Дата: {date}, время: {time}"""

MAX_CONTEXT_MESSAGES = 50
MAX_TOOL_RESULT_LENGTH = 2000


class ConversationContext:
    """Manages conversation history with optional cloud persistence and summarization."""

    def __init__(self, storage=None, summarizer=None, max_messages: int = 30, db_connection_factory=None, tool_count: int = 0):
        self.messages: list[Message] = []
        self.storage = storage          # StorageBackend (optional)
        self.summarizer = summarizer    # Summarizer (optional)
        self.max_messages = max_messages
        self._summaries: list[str] = []
        self._db_factory = db_connection_factory  # async callable returning aiosqlite.Connection
        self._session_context: str = ""  # cached notes/reminders for system prompt
        self._habits_context: str = ""  # cached symbiont habits for system prompt
        self.plan_context: str = ""   # active plan state for system prompt
        self.tool_count = tool_count    # injected from ToolRegistry after registration
        self.task_brief: str = ""
        self._custom_prompts: list[dict] = []  # [{role, content}, ...]
        self._nexus_md: str = ""  # cached NEXUS.md project knowledge
        self._project_root: str = ""  # project root for NEXUS.md reloading
        self._working_project_md: str = ""  # dynamic working project CLAUDE.md
        self._working_project_root: str = ""  # root of currently loaded working project
        self._core_memory_context: str = ""  # cached core memory for system prompt
        self._soul_context: str = ""  # cached soul/personality context
        # Strategic compaction tracking
        self._tool_call_count: int = 0
        self._edit_call_count: int = 0
        self._compaction_threshold: int = 20
        self._needs_compaction: bool = False

    def load_project_knowledge(self, project_root: str) -> None:
        """Load NEXUS.md from project root, cache for system prompt injection."""
        import os
        self._project_root = project_root
        nexus_path = os.path.join(project_root, "NEXUS.md")
        try:
            with open(nexus_path, "r", encoding="utf-8") as f:
                content = f.read()
            if len(content) > 4000:
                content = content[:4000] + "\n... [truncated]"
            self._nexus_md = content
            logger.info(f"Loaded NEXUS.md ({len(content)} chars)")
        except FileNotFoundError:
            logger.warning(f"NEXUS.md not found at {nexus_path}")
            self._nexus_md = ""
        except Exception as e:
            logger.warning(f"Failed to load NEXUS.md: {e}")
            self._nexus_md = ""

    def reload_project_knowledge(self) -> bool:
        """Reload project knowledge from disk. Returns True on success."""
        if not self._project_root:
            return False
        self.load_project_knowledge(self._project_root)
        return bool(self._nexus_md)

    def load_working_project(self, project_root: str) -> bool:
        """Load CLAUDE.md/NEXUS.md from an external project for context injection.

        Also propagates workspace to file tools and shell so they resolve
        relative paths to the working project, not to user home or NEXUS root.

        Skips if same as NEXUS self-project or already loaded for this root.
        Returns True if loaded successfully.
        """
        import os
        # Normalize for comparison
        norm_root = os.path.normpath(project_root)
        norm_self = os.path.normpath(self._project_root) if self._project_root else ""

        # Skip if this IS the NEXUS project (avoid duplication)
        if norm_self and os.path.normcase(norm_root) == os.path.normcase(norm_self):
            return False

        # Skip if already loaded for this root
        if self._working_project_root and os.path.normcase(norm_root) == os.path.normcase(os.path.normpath(self._working_project_root)):
            return True

        # Propagate workspace to tools (critical — this is what makes tools workspace-aware)
        self._sync_workspace_to_tools(project_root)

        # Try CLAUDE.md first, then NEXUS.md
        for filename in ("CLAUDE.md", "NEXUS.md"):
            filepath = os.path.join(project_root, filename)
            try:
                with open(filepath, "r", encoding="utf-8") as f:
                    content = f.read()
                if len(content) > 4000:
                    content = content[:4000] + "\n... [truncated]"
                self._working_project_md = content
                self._working_project_root = project_root
                logger.info(f"Loaded working project {filename} from {project_root} ({len(content)} chars)")
                return True
            except FileNotFoundError:
                continue
            except Exception as e:
                logger.warning(f"Failed to load {filename} from {project_root}: {e}")
                continue

        # No project docs found — still set root so workspace persists in UI
        self._working_project_root = project_root
        self._working_project_md = ""
        return False

    @staticmethod
    def _sync_workspace_to_tools(project_root: str) -> None:
        """Propagate workspace path to file_management and shell tools."""
        try:
            from tools.file_management import set_workspace as fm_set_workspace
            fm_set_workspace(project_root)
        except Exception as e:
            logger.warning(f"Failed to sync workspace to file tools: {e}")
        try:
            from tools.shell import set_workspace as shell_set_workspace
            shell_set_workspace(project_root)
        except Exception as e:
            logger.warning(f"Failed to sync workspace to shell: {e}")

    def clear_workspace(self) -> None:
        """Clear workspace from context AND tools."""
        self._working_project_md = ""
        self._working_project_root = ""
        self._sync_workspace_to_tools("")

    def _safe_trim(self, messages: list[Message], keep: int) -> list[Message]:
        """Trim messages to `keep` count without breaking tool call pairs.

        Ensures the first message after trim is not role="tool"
        (which would be orphaned without its preceding assistant tool_calls).
        """
        trimmed = messages[-keep:]
        while trimmed and trimmed[0].role == "tool":
            trimmed = trimmed[1:]
        return trimmed

    def add_message(self, role: str, content: str | list) -> None:
        """Add a message to context (sync, no persistence)."""
        self.messages.append(Message(role=role, content=content))
        # Hard trim at 1.5x max to prevent unbounded growth
        limit = int(self.max_messages * 1.5)
        if len(self.messages) > limit:
            self.messages = self._safe_trim(self.messages, self.max_messages)

    async def add_message_async(self, role: str, content: str | list) -> None:
        """Add message and persist to cloud storage."""
        self.add_message(role, content)
        if self.storage:
            try:
                text = content if isinstance(content, str) else str(content)
                await self.storage.save_message(role, text, "default")
            except Exception as e:
                logger.warning(f"Failed to persist message: {e}")
        await self.maybe_summarize()

    def get_context_token_estimate(self) -> int:
        total_chars = sum(len(m.content) if isinstance(m.content, str) else len(str(m.content)) for m in self.messages)
        return total_chars // 4

    async def maybe_summarize(self) -> None:
        """Summarize old messages if context exceeds max_messages or token estimate.

        Non-destructive: originals are already persisted in the DB via save_message().
        This only removes messages from the in-memory context window, replacing them
        with a compact summary. Summaries are saved with a msg_range reference so
        originals can be recovered from the conversations/session_messages tables.
        """
        if not self.summarizer:
            return
        token_estimate = self.get_context_token_estimate()
        if len(self.messages) <= self.max_messages and token_estimate < 12000:
            return

        # Phase 1: Mask old tool results (cheap, no LLM call)
        KEEP_RECENT = 10
        masked_count = 0
        for i, msg in enumerate(self.messages):
            if i >= len(self.messages) - KEEP_RECENT:
                break
            if msg.role == "tool" and isinstance(msg.content, str) and len(msg.content) > 200:
                original_len = len(msg.content)
                msg.content = f"[Tool result — {original_len} chars, masked]"
                masked_count += 1

        if masked_count > 0:
            logger.info(f"Masked {masked_count} old tool results")

        # Re-check if masking was enough
        token_estimate = self.get_context_token_estimate()
        if len(self.messages) <= self.max_messages and token_estimate < 12000:
            return

        # Phase 2: LLM summarization for remaining overflow
        # Originals stay in DB — we only evict from in-memory context
        batch_size = max(len(self.messages) - self.max_messages, len(self.messages) // 3)
        to_summarize = self.messages[:batch_size]
        remaining = self.messages[batch_size:]

        # Only summarize user/assistant messages (skip tool results)
        msgs_for_summary = [
            {
                "role": m.role,
                "content": m.content if isinstance(m.content, str) else str(m.content),
            }
            for m in to_summarize
            if m.role in ("user", "assistant")
        ]

        if msgs_for_summary:
            summary = await self.summarizer.summarize(msgs_for_summary)
            if summary:
                self._summaries.append(summary)
                if self.storage:
                    try:
                        # Save with clear range reference for traceability
                        msg_range = f"batch_{len(self._summaries)}_msgs_{len(msgs_for_summary)}"
                        await self.storage.save_summary(
                            "default", summary, msg_range
                        )
                    except Exception as e:
                        logger.warning(f"Failed to save summary: {e}")

        self.messages = remaining

    async def load_summaries(self) -> None:
        """Load existing summaries from storage on startup."""
        if not self.storage:
            return
        try:
            summaries = await self.storage.get_summaries("default", limit=5)
            self._summaries = [s["summary"] for s in summaries]
        except Exception as e:
            logger.warning(f"Failed to load summaries: {e}")

    def add_tool_result(self, tool_call_id: str, content: str) -> None:
        if len(content) > MAX_TOOL_RESULT_LENGTH:
            content = content[:MAX_TOOL_RESULT_LENGTH] + "\n... [truncated]"
        self.messages.append(Message(role="tool", content=content, tool_call_id=tool_call_id))

    def add_assistant_tool_calls(self, content: str, tool_calls: list) -> None:
        self.messages.append(Message(role="assistant", content=content or "", tool_calls=tool_calls))

    def get_messages(self, memory_context: str = "") -> list[Message]:
        """Build full context: system prompt + summaries + memories + notes/reminders + conversation."""
        now = datetime.now()
        system_content = SYSTEM_PROMPT.format(
            date=now.strftime("%Y-%m-%d"),
            time=now.strftime("%H:%M"),
            tool_count=self.tool_count,
        )

        # Add soul/personality context (identity + adaptive tone + relationship)
        if self._soul_context:
            system_content += f"\n\n{self._soul_context}"

        # Add core memory (always in context — user profile, persona notes, goals)
        if self._core_memory_context:
            system_content += f"\n\n<core_memory>\n{self._core_memory_context}\n</core_memory>"

        # Add summaries of past conversations
        if self._summaries:
            system_content += "\n\n<conversation_history>\n"
            system_content += "\n".join(f"- {s}" for s in self._summaries[-3:])
            system_content += "\n</conversation_history>"

        # Add relevant memories
        if memory_context:
            system_content += f"\n\n<memories>\n{memory_context}\n</memories>"

        # Add active notes/reminders context (from _session_context cache)
        if self._session_context:
            system_content += f"\n\n{self._session_context}"

        # Add symbiont habits context
        if self._habits_context:
            system_content += f"\n\n{self._habits_context}"

        # Add self-knowledge from NEXUS.md
        if self._nexus_md:
            system_content += f"\n\n<self_knowledge>\n{self._nexus_md}\n</self_knowledge>"

        # Add working project knowledge (dynamic, from file tool access)
        if self._working_project_root:
            workspace_block = f"\n\n<workspace root=\"{self._working_project_root}\">\n"
            workspace_block += "IMPORTANT: All file tools (read_file, edit_file, list_project, list_directory, create_file) "
            workspace_block += f"resolve relative paths to THIS workspace: {self._working_project_root}\n"
            workspace_block += "Use relative paths (e.g. 'src/main.py') or absolute paths within this directory.\n"
            workspace_block += f"Shell (execute_shell) cwd is also set to: {self._working_project_root}\n"
            if self._working_project_md:
                workspace_block += f"\nProject docs:\n{self._working_project_md}\n"
            workspace_block += "</workspace>"
            system_content += workspace_block
        elif self._working_project_md:
            system_content += f"\n\n<working_project>\n{self._working_project_md}\n</working_project>"

        if self.plan_context:
            system_content += f"\n\n<execution_plan>\n{self.plan_context}\n</execution_plan>"

        if self.task_brief:
            system_content += f"\n\n<current_task>\n{self.task_brief}\n</current_task>"

        system_msg = Message(role="system", content=system_content)
        extra = [Message(role=p["role"], content=p["content"]) for p in self._custom_prompts]
        return [system_msg] + extra + self.messages

    async def refresh_session_context(self) -> None:
        """Refresh cached notes/reminders for system prompt injection."""
        if not self._db_factory:
            return
        try:
            db = await self._db_factory()
            parts = []
            try:
                # Active TODOs
                cursor = await db.execute(
                    "SELECT id, title, list_name FROM notes WHERE is_done = 0 ORDER BY id LIMIT 10"
                )
                notes = await cursor.fetchall()
                if notes:
                    lines = ["# Active TODOs:"]
                    for n in notes:
                        tag = f" [{n[2]}]" if n[2] != "default" else ""
                        lines.append(f"- #{n[0]} {n[1]}{tag}")
                    parts.append("\n".join(lines))

                # Today's reminders
                today = date.today().isoformat()
                cursor = await db.execute(
                    "SELECT id, text, remind_at FROM reminders "
                    "WHERE is_done = 0 AND remind_at LIKE ? ORDER BY remind_at LIMIT 10",
                    (f"{today}%",),
                )
                reminders = await cursor.fetchall()
                if reminders:
                    lines = ["# Today's reminders:"]
                    for r in reminders:
                        try:
                            dt = datetime.fromisoformat(r[2])
                            time_str = dt.strftime("%H:%M")
                        except ValueError:
                            time_str = r[2]
                        lines.append(f"- #{r[0]} [{time_str}] {r[1]}")
                    parts.append("\n".join(lines))
            finally:
                await db.close()  # aiosqlite doesn't support async with on connection objects from factory

            self._session_context = "\n\n".join(parts)
        except Exception as e:
            logger.warning(f"Failed to refresh session context: {e}")
        await self.refresh_custom_prompts()

    async def refresh_custom_prompts(self) -> None:
        if not self._db_factory:
            return
        try:
            db = await self._db_factory()
            try:
                cursor = await db.execute(
                    "SELECT role, content FROM prompts WHERE active = 1 ORDER BY created_at"
                )
                rows = await cursor.fetchall()
                self._custom_prompts = [{"role": r[0], "content": r[1]} for r in rows]
            finally:
                await db.close()
        except Exception as e:
            logger.warning(f"Failed to refresh custom prompts: {e}")

    async def refresh_symbiont_context(self, engine) -> None:
        """Refresh habits context for system prompt injection."""
        try:
            if engine and engine.habit_tracker:
                self._habits_context = await engine.habit_tracker.get_habits_context()
        except Exception as e:
            logger.warning(f"Failed to refresh symbiont context: {e}")

    async def refresh_core_memory(self, core_memory_mgr) -> None:
        """Refresh cached core memory for system prompt injection."""
        try:
            from config import settings
            # Convert token budget to approximate char budget (4 chars ≈ 1 token)
            max_chars = getattr(settings, "core_memory_max_tokens", 800) * 4
            self._core_memory_context = core_memory_mgr.get_context_string(max_chars=max_chars)
        except Exception as e:
            logger.warning(f"Failed to refresh core memory: {e}")

    async def refresh_soul_context(self, soul_engine, user_message: str = "") -> None:
        """Refresh cached soul/personality context with sentiment detection."""
        try:
            sentiment = None
            if user_message:
                sentiment = soul_engine.detect_sentiment(user_message)
            self._soul_context = soul_engine.render_soul_block(sentiment)
        except Exception as e:
            logger.warning(f"Failed to refresh soul context: {e}")

    def track_tool_call(self, tool_name: str) -> None:
        """Track tool usage. Sets _needs_compaction flag when threshold reached."""
        self._tool_call_count += 1
        if tool_name in ("edit_file", "create_file"):
            self._edit_call_count += 1
        if self._tool_call_count >= self._compaction_threshold:
            self._needs_compaction = True

    async def strategic_compact(self) -> str:
        """Proactive compaction: keep recent edit context, summarize or mask the rest."""
        KEEP_RECENT = 5
        masked_count = 0

        # Mask old tool results, keeping KEEP_RECENT most recent ones intact
        tool_indices = [i for i, m in enumerate(self.messages) if m.role == "tool"]
        mask_until = len(tool_indices) - KEEP_RECENT

        for idx, i in enumerate(tool_indices):
            if idx >= mask_until:
                break
            msg = self.messages[i]
            if isinstance(msg.content, str) and len(msg.content) > 200:
                original_len = len(msg.content)
                msg.content = f"[Tool result — {original_len} chars, compacted]"
                masked_count += 1

        compacted_info = f"strategic_compact: masked {masked_count} tool results ({self._tool_call_count} tool calls, {self._edit_call_count} edits)"
        logger.info(compacted_info)

        # If still over threshold, run LLM summarization
        token_estimate = self.get_context_token_estimate()
        if len(self.messages) > self.max_messages or token_estimate >= 12000:
            await self.maybe_summarize()

        # Reset counters
        self._tool_call_count = 0
        self._edit_call_count = 0
        self._needs_compaction = False

        return compacted_info

    def load_from_history(self, messages: list[dict]) -> None:
        """Reset context and load conversation history from DB records for session switching.

        Keeps system prompt context (_session_context, _habits_context, _nexus_md, _custom_prompts)
        intact — those are global, not per-session.
        """
        self.messages.clear()
        self._summaries.clear()
        self.plan_context = ""
        self.task_brief = ""
        self._working_project_md = ""
        self._working_project_root = ""
        self._tool_call_count = 0
        self._edit_call_count = 0
        self._needs_compaction = False
        # Clear workspace in tools when switching sessions
        self._sync_workspace_to_tools("")

        for msg in messages:
            role = msg.get("role", "user")
            content = msg.get("content", "")
            if role in ("user", "assistant") and content:
                self.messages.append(Message(role=role, content=content))

    def clear(self) -> None:
        self.messages.clear()
        self._summaries.clear()
        self._session_context = ""
        self._habits_context = ""
        self.plan_context = ""
        self.task_brief = ""
        self._working_project_md = ""
        self._working_project_root = ""
        self._tool_call_count = 0
        self._edit_call_count = 0
        self._needs_compaction = False
        # Clear workspace in tools
        self._sync_workspace_to_tools("")
