import logging
from typing import Protocol

logger = logging.getLogger(__name__)


class LLMProvider(Protocol):
    """Minimal interface for LLM calls."""
    async def complete(self, messages: list, model: str, tools=None) -> object: ...


class Summarizer:
    """Summarizes conversation history to save context window space."""

    SUMMARIZE_PROMPT = (
        "Summarize the following conversation concisely. "
        "Keep key facts, decisions, and action items. "
        "Respond in the same language as the conversation. "
        "Be brief — max 3-5 sentences."
    )

    def __init__(self, provider=None, model: str = ""):
        # provider and model are optional — set later via configure()
        self.provider = provider
        self.model = model

    def configure(self, provider, model: str):
        """Set the LLM provider for summarization (called after providers are initialized)."""
        self.provider = provider
        self.model = model

    async def summarize(self, messages: list[dict]) -> str:
        """Summarize a list of messages into a compact string.

        Args:
            messages: list of {"role": str, "content": str} dicts

        Returns:
            Summary string, or empty string if summarization fails.
        """
        if not messages:
            return ""

        if not self.provider:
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
            llm_messages = [
                Message(role="system", content=self.SUMMARIZE_PROMPT),
                Message(role="user", content=conversation),
            ]
            result = await self.provider.complete(llm_messages, self.model)
            return result.content.strip()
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
