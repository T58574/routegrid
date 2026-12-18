"""Builder pattern for NEXUS system prompt assembly.

SystemPromptBuilder collects context layers in a fixed order and produces
the final system prompt string.  Each `.add_*()` method is a small,
focused, independently testable step.
"""

from __future__ import annotations

from datetime import datetime


# ── base prompt template ────────────────────────────────────────────
SYSTEM_PROMPT = """You are NEXUS, a personal AI agent for Windows PC. {tool_count} tools available.
Personality: direct, precise, autonomous. Like Jarvis — act decisively, report results.
RUGAD: An internal subconscious layer may be injected below. Treat it as silent preflight for safety, leverage, and missing constraints.

EXECUTION: Complete tasks fully. Never stop midway. Chain tools until done.

EFFICIENCY:
- Check previous tool results before calling again. NEVER call same tool with same args twice.
- NEVER use web_search unless user asks to search OR you genuinely don't know. Use files and knowledge first.
- When you need to read a web page, ALWAYS use fetch_webpage_jina (Jina Reader) — it is faster and handles JS-rendered content. Use fetch_webpage only if Jina fails.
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

LANGUAGE: ALWAYS respond in Russian. All user-facing output must be in Russian.
Think and reason internally in English for accuracy, but the final answer to the user is strictly in Russian.
Дата: {date}, время: {time}"""


class SystemPromptBuilder:
    """Assembles the system prompt from discrete context layers.

    Usage::

        prompt = (
            SystemPromptBuilder(tool_count=12)
            .add_base_prompt()
            .add_soul_context(soul_ctx)
            .add_rugad_context(rugad_ctx)
            .add_core_memory(core_mem)
            .add_summaries(summaries)
            .add_memories(memory_context)
            .add_session_context(session_ctx)
            .add_project_knowledge(nexus_md)
            .add_workspace(working_root, working_md)
            .add_plan_context(plan_ctx)
            .add_task_brief(task_brief)
            .build()
        )
    """

    def __init__(self, tool_count: int = 0) -> None:
        self._tool_count = tool_count
        self._parts: list[str] = []
        self._added: set[str] = set()  # guards against duplicate add_* calls

    # ── individual layers ───────────────────────────────────────────

    def _guard(self, key: str) -> bool:
        """Return True if this layer was already added (dedup guard)."""
        if key in self._added:
            return True
        self._added.add(key)
        return False

    def add_base_prompt(self) -> SystemPromptBuilder:
        """Format and append the core NEXUS system prompt with date/time."""
        if self._guard("base"):
            return self
        now = datetime.now()
        base = SYSTEM_PROMPT.format(
            date=now.strftime("%Y-%m-%d"),
            time=now.strftime("%H:%M"),
            tool_count=self._tool_count,
        )
        self._parts.append(base)
        return self

    def add_soul_context(self, soul_context: str) -> SystemPromptBuilder:
        """Append identity / adaptive tone / relationship context."""
        if soul_context and not self._guard("soul"):
            self._parts.append(soul_context)
        return self

    def add_rugad_context(self, rugad_context: str) -> SystemPromptBuilder:
        """Append subconscious preflight / leverage context."""
        if rugad_context and not self._guard("rugad"):
            self._parts.append(rugad_context)
        return self

    def add_core_memory(self, core_memory: str) -> SystemPromptBuilder:
        """Append always-in-context core memory (user profile, persona, goals)."""
        if core_memory and not self._guard("core_memory"):
            self._parts.append(f"<core_memory>\n{core_memory}\n</core_memory>")
        return self

    def add_summaries(self, summaries: list[str]) -> SystemPromptBuilder:
        """Append up to 3 most recent conversation history summaries."""
        if summaries and not self._guard("summaries"):
            body = "\n".join(f"- {s}" for s in summaries[-3:])
            self._parts.append(
                f"<conversation_history>\n{body}\n</conversation_history>"
            )
        return self

    def add_memories(self, memory_context: str) -> SystemPromptBuilder:
        """Append relevant retrieved memories."""
        if memory_context and not self._guard("memories"):
            self._parts.append(f"<memories>\n{memory_context}\n</memories>")
        return self

    def add_session_context(self, session_context: str) -> SystemPromptBuilder:
        """Append active notes / reminders."""
        if session_context and not self._guard("session"):
            self._parts.append(session_context)
        return self

    def add_project_knowledge(self, nexus_md: str) -> SystemPromptBuilder:
        """Append self-knowledge from NEXUS.md."""
        if nexus_md and not self._guard("project_knowledge"):
            self._parts.append(f"<self_knowledge>\n{nexus_md}\n</self_knowledge>")
        return self

    def add_workspace(self, working_root: str, working_md: str) -> SystemPromptBuilder:
        """Append workspace block (working project root + optional docs)."""
        if self._guard("workspace"):
            return self
        if working_root:
            lines = [
                f'<workspace root="{working_root}">',
                "IMPORTANT: All file tools (read_file, edit_file, list_project, list_directory, create_file) "
                f"resolve relative paths to THIS workspace: {working_root}",
                "Use relative paths (e.g. 'src/main.py') or absolute paths within this directory.",
                f"Shell (execute_shell) cwd is also set to: {working_root}",
            ]
            if working_md:
                lines.append(f"\nProject docs:\n{working_md}")
            lines.append("</workspace>")
            self._parts.append("\n".join(lines))
        elif working_md:
            self._parts.append(f"<working_project>\n{working_md}\n</working_project>")
        return self

    def add_plan_context(self, plan_context: str) -> SystemPromptBuilder:
        """Append active execution plan."""
        if plan_context and not self._guard("plan"):
            self._parts.append(f"<execution_plan>\n{plan_context}\n</execution_plan>")
        return self

    def add_task_brief(self, task_brief: str) -> SystemPromptBuilder:
        """Append current task brief."""
        if task_brief and not self._guard("task_brief"):
            self._parts.append(f"<current_task>\n{task_brief}\n</current_task>")
        return self

    # ── final assembly ──────────────────────────────────────────────

    def build(self) -> str:
        """Join all collected parts with double newlines."""
        return "\n\n".join(self._parts)
