"""Multi-agent orchestrator — facade composing all mixins."""

from core.multi_orchestrator._backends import BackendsMixin
from core.multi_orchestrator._decomposition import DecompositionMixin
from core.multi_orchestrator._execution import ExecutionMixin
from core.multi_orchestrator._settings import SettingsMixin
from core.multi_orchestrator._types import AgentEvent, AgentSpec
from core.multi_orchestrator._validation import ValidationMixin


class MultiOrchestrator(
    SettingsMixin,
    ValidationMixin,
    DecompositionMixin,
    ExecutionMixin,
    BackendsMixin,
):
    """Composes all mixin capabilities. SettingsMixin provides __init__."""

    pass


__all__ = ["MultiOrchestrator", "AgentSpec", "AgentEvent"]
