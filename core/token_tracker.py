"""Centralized token tracking for the Orchestrator."""

from __future__ import annotations


class TokenTracker:
    """Tracks token usage per-message and per-session.

    Naming convention:
      total_*  — cumulative across the entire session
      msg_*    — reset each user message (current turn only)
      last_*   — snapshot from the most recent LLM call
    """

    __slots__ = (
        "total_input",
        "total_output",
        "total_requests",
        "total_subagent",
        "msg_input",
        "msg_output",
        "providers_used",
        "last_provider",
        "last_model",
        "last_input_tokens",
        "last_context_window",
    )

    def __init__(self) -> None:
        # Session-lifetime accumulators
        self.total_input: int = 0
        self.total_output: int = 0
        self.total_requests: int = 0
        self.total_subagent: int = 0
        # Per-message (reset on each user turn)
        self.msg_input: int = 0
        self.msg_output: int = 0
        # Provider tracking
        self.providers_used: set[str] = set()
        self.last_provider: str = ""
        self.last_model: str = ""
        self.last_input_tokens: int = 0
        self.last_context_window: int = 0

    def record_completion(
        self,
        input_tokens: int,
        output_tokens: int,
        provider: str,
        model: str,
        context_window: int = 0,
    ) -> None:
        """Record tokens from a single LLM completion."""
        self.total_input += input_tokens
        self.total_output += output_tokens
        self.msg_input += input_tokens
        self.msg_output += output_tokens
        self.total_requests += 1
        self.providers_used.add(provider)
        self.last_provider = provider
        self.last_model = model
        self.last_input_tokens = input_tokens
        if context_window:
            self.last_context_window = context_window

    def record_subagent(self, tokens: int) -> None:
        """Record tokens consumed by sub-agents."""
        self.total_subagent += tokens

    def reset_message(self) -> None:
        """Reset per-message counters (called at the start of each agent loop)."""
        self.msg_input = 0
        self.msg_output = 0

    def get_session_totals(self) -> dict:
        """Return full session stats dict (matches the old get_session_stats format)."""
        return {
            "input_tokens": self.msg_input,
            "output_tokens": self.msg_output,
            "total_tokens": self.msg_input + self.msg_output,
            "total_session_input": self.total_input,
            "total_session_output": self.total_output,
            "total_session_tokens": self.total_input + self.total_output,
            "requests": self.total_requests,
            "providers_used": list(self.providers_used),
            "subagent_tokens": self.total_subagent,
            "last_provider": self.last_provider,
            "last_model": self.last_model,
        }

    def get_message_totals(self) -> tuple[int, int]:
        """Return (msg_input, msg_output) for the current message."""
        return self.msg_input, self.msg_output

    def format_stats(self) -> str:
        """Human-readable one-liner of session totals."""
        total = self.total_input + self.total_output
        return (
            f"{total} tokens across {self.total_requests} requests"
        )
