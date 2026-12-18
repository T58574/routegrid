import asyncio
import logging
from typing import Protocol

from providers.base import TaskType

logger = logging.getLogger(__name__)


class LLMGateway(Protocol):
    """Minimal centralized gateway interface for LLM calls."""

    async def complete(self, messages: list, task_type, **kwargs) -> object: ...


class Summarizer:
    """Summarizes conversation history to save context window space.

    Non-destructive: originals are always preserved in the DB
    (conversations / session_messages tables). Summaries are a separate
    layer stored in `summaries` table with a reference to the original range.
    """

    SUMMARIZE_PROMPT = (
        "Summarize the following conversation concisely. "
        "Keep key facts, decisions, and action items. "
        "Respond in the same language as the conversation. "
        "Be brief — max 3-5 sentences."
    )

    def __init__(self, llm_gateway: LLMGateway | None = None, model: str = ""):
        self.llm_gateway = llm_gateway
        self.model = model
        self._lock = asyncio.Lock()
        # Metrics
        self.total_summarizations: int = 0
        self.total_messages_summarized: int = 0
        self.last_summary_at: str = ""

    def configure(self, llm_gateway: LLMGateway | None, model: str):
        """Set the centralized LLM gateway for summarization."""
        self.llm_gateway = llm_gateway
        self.model = model

    async def summarize(self, messages: list[dict]) -> str:
        """Summarize a list of messages into a compact string.

        Thread-safe: uses asyncio.Lock to prevent concurrent summarization
        from racing on context modifications.

        Args:
            messages: list of {"role": str, "content": str} dicts

        Returns:
            Summary string, or empty string if summarization fails.
        """
        if not messages:
            return ""

        async with self._lock:
            return await self._do_summarize(messages)

    async def _do_summarize(self, messages: list[dict]) -> str:
        """Internal summarization (lock already held)."""
        if not self.llm_gateway:
            # No LLM available — fall back to simple truncation
            return self._fallback_summarize(messages)

        # Build conversation text
        conversation = "\n".join(
            f"{m['role'].upper()}: {m['content']}"
            for m in messages
            if isinstance(m.get("content"), str)
        )

        try:
            from providers.base import Message
            from datetime import datetime

            llm_messages = [
                Message(role="system", content=self.SUMMARIZE_PROMPT),
                Message(role="user", content=conversation),
            ]
            result, _, _ = await self.llm_gateway.complete(
                llm_messages,
                TaskType.CHAT,
                model=self.model,
                prefer_light=True,
                purpose="memory_summary",
            )
            if result is None:
                return self._fallback_summarize(messages)
            summary = result.content.strip()

            # Update metrics
            self.total_summarizations += 1
            self.total_messages_summarized += len(messages)
            self.last_summary_at = datetime.now().isoformat()

            return summary
        except Exception as e:
            logger.warning(f"LLM summarization failed: {e}, using fallback")
            return self._fallback_summarize(messages)

    def _fallback_summarize(self, messages: list[dict]) -> str:
        """Simple fallback: take first 100 chars of each message."""
        lines = []
        for m in messages:
            content = m.get("content", "")
            if isinstance(content, str) and content.strip():
                truncated = content[:100] + "..." if len(content) > 100 else content
                lines.append(f"[{m['role']}] {truncated}")
        return "\n".join(lines[-10:])  # last 10 messages only

    def get_metrics(self) -> dict:
        """Return summarizer metrics for observability."""
        return {
            "total_summarizations": self.total_summarizations,
            "total_messages_summarized": self.total_messages_summarized,
            "last_summary_at": self.last_summary_at,
            "has_provider": self.llm_gateway is not None,
        }
