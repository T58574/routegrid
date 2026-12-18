"""NEXUS Core module — orchestration, routing, planning, personality, and bridges."""

from core.bridge_manager import BridgeManager
from core.context import ConversationContext
from core.hooks import BaseHook, HookEvent, HookManager, HookResult
from core.orchestrator import Orchestrator
from core.planner import (
    AgentPlan,
    AgentPlanner,
    ExecutionGroup,
    ParallelPlan,
    ParallelPlanStep,
    PlanStep,
)
from core.protocols import (
    ContextProtocol,
    HookManagerProtocol,
    PlannerProtocol,
    RouterProtocol,
    SkillRouterProtocol,
    SoulProtocol,
)
from core.router import ProviderRouter
from core.session import StateTracker
from core.skills import SkillMatch, SkillRouter
from core.soul import SentimentResult, SoulEngine
from core.subagent import SubAgent, SubAgentCoordinator, SubAgentResult

__all__ = [
    # Main entry point
    "Orchestrator",
    # Bridge management
    "BridgeManager",
    # Routing
    "ProviderRouter",
    # Context
    "ConversationContext",
    # Planning
    "AgentPlanner",
    "AgentPlan",
    "PlanStep",
    "ParallelPlan",
    "ParallelPlanStep",
    "ExecutionGroup",
    # Skills
    "SkillRouter",
    "SkillMatch",
    # Soul / Personality
    "SoulEngine",
    "SentimentResult",
    # Hooks
    "HookManager",
    "HookEvent",
    "HookResult",
    "BaseHook",
    # Sub-agents
    "SubAgent",
    "SubAgentCoordinator",
    "SubAgentResult",
    # Session
    "StateTracker",
    # Protocols
    "RouterProtocol",
    "ContextProtocol",
    "PlannerProtocol",
    "SkillRouterProtocol",
    "SoulProtocol",
    "HookManagerProtocol",
]
