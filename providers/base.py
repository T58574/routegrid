import logging
import time
from abc import ABC, abstractmethod
from enum import Enum
from typing import AsyncGenerator, Optional
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

class TaskType(Enum):
    CHAT = "chat"
    REASONING = "reasoning"
    CODING = "coding"
    VISION = "vision"
    STT = "stt"

@dataclass
class Message:
    role: str  # "system", "user", "assistant", "tool"
    content: str | list  # str or list for multimodal
    tool_calls: list = field(default_factory=list)
    tool_call_id: str = ""

@dataclass
class CompletionResult:
    content: str
    tool_calls: list = field(default_factory=list)
    provider: str = ""
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0

def content_to_str(content: str | list) -> str:
    """Extract text from multimodal content list. Returns str as-is."""
    if isinstance(content, str):
        return content
    # content is a list of parts like [{"type": "text", "text": "..."}, {"type": "image_url", ...}]
    texts = []
    for part in content:
        if isinstance(part, dict) and part.get("type") == "text":
            texts.append(part.get("text", ""))
        elif isinstance(part, str):
            texts.append(part)
    return "\n".join(texts) if texts else ""


class BaseProvider(ABC):
    name: str = ""
    supports_streaming: bool = False
    supports_tools: bool = True

    @abstractmethod
    async def complete(
        self,
        messages: list[Message],
        model: str,
        tools: Optional[list] = None,
        stream: bool = False,
    ) -> CompletionResult:
        pass

    async def stream(
        self,
        messages: list[Message],
        model: str,
        tools: Optional[list] = None,
    ) -> AsyncGenerator[str, None]:
        """Yield text chunks as they arrive from the provider.

        Default implementation falls back to complete() and yields the full result.
        Override in providers that support true streaming.
        """
        result = await self.complete(messages, model, tools=tools)
        if result.content:
            yield result.content

    @abstractmethod
    def is_available(self) -> bool:
        """Check if provider has quota remaining."""
        pass

    def get_model_for_task(
        self,
        task_type: TaskType,
        light: bool = False,
        max_tier: int = 3,
        required_capabilities: list[str] | None = None,
    ) -> str:
        """Return best available model from MODEL_CHAINS for given task type.

        Walks the chain in priority order, skipping models on per-model cooldown,
        models exceeding max_tier (1=best only, 2=medium+, 3=any), and models
        missing required_capabilities (empty list or None = no filter).
        Stores task_type/light for _get_next_model() calls during complete() retries.
        """
        self._last_task_type = task_type
        self._last_light = light
        chains = getattr(self, 'MODEL_CHAINS_LIGHT', None) if light else getattr(self, 'MODEL_CHAINS', None)
        if not chains:
            return ""
        chain = chains.get(task_type, chains.get(TaskType.CHAT, []))
        now = time.time()
        cooldowns = getattr(self, '_mcooldowns', {})
        model_tiers = getattr(self, 'model_tiers', {})
        model_metadata = getattr(self, 'model_metadata', {})
        caps_required = set(required_capabilities) if required_capabilities else set()

        def _has_capabilities(model: str) -> bool:
            if not caps_required:
                return True
            model_caps = set(model_metadata.get(model, {}).get("capabilities", []))
            return caps_required.issubset(model_caps)

        for model in chain:
            if cooldowns.get(model, 0) < now and model_tiers.get(model, 2) <= max_tier and _has_capabilities(model):
                return model
        # Fallback: ignore tier ONLY when no tier constraint (max_tier=3)
        # When max_tier < 3, return "" to let router escalate to next tier
        if max_tier >= 3:
            for model in chain:
                if cooldowns.get(model, 0) < now and _has_capabilities(model):
                    return model
            return chain[0] if chain else ""
        return ""

    def _set_model_cooldown(self, model: str, seconds: float) -> None:
        """Set per-model cooldown (not provider-level)."""
        if not hasattr(self, '_mcooldowns'):
            self._mcooldowns: dict[str, float] = {}
        self._mcooldowns[model] = time.time() + seconds
        logger.info(f"{self.name}: model {model} on cooldown for {seconds}s")

    def _is_model_on_cooldown(self, model: str) -> bool:
        cooldowns = getattr(self, '_mcooldowns', {})
        return time.time() < cooldowns.get(model, 0)

    def _get_next_model(self, current_model: str) -> str | None:
        """Get next available model in chain after current_model."""
        task_type = getattr(self, '_last_task_type', TaskType.CHAT)
        light = getattr(self, '_last_light', False)
        chains = getattr(self, 'MODEL_CHAINS_LIGHT', None) if light else getattr(self, 'MODEL_CHAINS', None)
        if not chains:
            return None
        chain = chains.get(task_type, chains.get(TaskType.CHAT, []))
        found_current = False
        now = time.time()
        cooldowns = getattr(self, '_mcooldowns', {})
        for model in chain:
            if model == current_model:
                found_current = True
                continue
            if found_current and cooldowns.get(model, 0) < now:
                return model
        return None

    def get_model_context_window(self, model: str) -> int:
        """Return context window size for given model (default 8192)."""
        model_metadata = getattr(self, 'model_metadata', {})
        return model_metadata.get(model, {}).get("context_window", 8192)

    def get_quota_percent(self) -> float:
        """Return fraction of daily quota used (0.0 to 1.0). 0.0 = fresh, 1.0 = exhausted."""
        return 0.0

    def has_tpm_budget(self, estimated_tokens: int = 3000) -> bool:
        """Check if provider has enough tokens-per-minute budget for a request.

        Returns True by default — override in providers with tight TPM limits.
        """
        return True

    async def health_check(self) -> dict:
        """Check if provider API is reachable. Override for provider-specific checks."""
        return {"ok": self.is_available(), "latency_ms": 0, "error": None}
