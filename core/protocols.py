"""Protocol interfaces for the NEXUS Core module.

Defines structural typing contracts (PEP 544) for core components,
enabling loose coupling, dependency injection, and easy mocking in tests.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional, Protocol, runtime_checkable

if TYPE_CHECKING:
    from core.hooks import BaseHook, HookEvent, HookResult
    from core.planner import AgentPlan, ParallelPlan
    from core.skills import SkillMatch
    from core.soul import SentimentResult
    from providers.base import BaseProvider, Message, TaskType


@runtime_checkable
class RouterProtocol(Protocol):
    """Protocol for provider routing and health tracking."""

    def select_provider(
        self,
        task_type: TaskType,
        prefer_light: bool = False,
        estimated_tokens: int = 0,
        needs_tools: bool = False,
        max_tier: int = 3,
    ) -> Optional[tuple[BaseProvider, str]]: ...

    def report_success(self, provider_name: str) -> None: ...

    def report_failure(self, provider_name: str) -> None: ...

    def report_rate_limit(self, provider_name: str, is_tpm: bool = False) -> None: ...


@runtime_checkable
class ContextProtocol(Protocol):
    """Protocol for conversation context management."""

    def get_messages(self, memory_context: str = "") -> list[Message]: ...

    def add_message(self, role: str, content: str | list) -> None: ...

    async def maybe_summarize(self) -> None: ...


@runtime_checkable
class PlannerProtocol(Protocol):
    """Protocol for task planning and complexity detection."""

    def should_plan(self, text: str, task_type: TaskType) -> bool: ...

    async def create_plan(
        self, text: str, provider: BaseProvider, model: str, tool_names: list[str]
    ) -> AgentPlan | None: ...

    def should_parallelize(self, text: str, task_type: TaskType) -> bool: ...

    async def create_parallel_plan(
        self, text: str, provider: BaseProvider, model: str, tool_names: list[str]
    ) -> ParallelPlan | None: ...


@runtime_checkable
class SkillRouterProtocol(Protocol):
    """Protocol for skill/shortcut matching and execution."""

    def try_match(self, text: str) -> SkillMatch | None: ...

    async def execute(self, match: SkillMatch) -> str: ...


@runtime_checkable
class SoulProtocol(Protocol):
    """Protocol for personality engine and sentiment detection."""

    def detect_sentiment(
        self, message: str, recent_msgs: list | None = None
    ) -> SentimentResult: ...

    def render_soul_block(self, sentiment: SentimentResult | None = None) -> str: ...

    async def update_relationship(
        self, event: str, data: dict | None = None
    ) -> None: ...


@runtime_checkable
class HookManagerProtocol(Protocol):
    """Protocol for hook lifecycle management."""

    async def fire(self, event: HookEvent, context: dict) -> list[HookResult]: ...

    def register(self, hook: BaseHook) -> None: ...
