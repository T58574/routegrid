"""Abstract base class for storage backends."""

from abc import ABC, abstractmethod


class StorageBackend(ABC):
    """Interface that all storage backends must implement."""

    @abstractmethod
    async def initialize(self) -> None:
        """Create tables / ensure schema exists."""

    # ── Memories ──

    @abstractmethod
    async def save_memory(self, content: str, category: str = "general",
                          importance: int = 5, ttl_days: int = 0) -> int:
        """Save a long-term memory. Returns the memory ID."""

    @abstractmethod
    async def search_memories(self, query: str, limit: int = 5) -> list[dict]:
        """Full-text search over memories. Returns list of dicts."""

    @abstractmethod
    async def delete_memory(self, memory_id: int) -> bool:
        """Delete a memory by ID. Returns True if deleted."""

    # ── Conversations ──

    @abstractmethod
    async def save_message(self, role: str, content: str, session_id: str = "default") -> None:
        """Persist a single chat message."""

    @abstractmethod
    async def get_recent_messages(self, n: int = 20, session_id: str = "default") -> list[dict]:
        """Get the N most recent messages for a session, oldest-first."""

    @abstractmethod
    async def clear_session(self, session_id: str = "default") -> int:
        """Delete all messages for a session. Returns count deleted."""

    # ── Summaries ──

    @abstractmethod
    async def save_summary(self, session_id: str, summary: str, msg_range: str = "") -> int:
        """Save a conversation summary. Returns the summary ID."""

    @abstractmethod
    async def get_summaries(self, session_id: str = "default", limit: int = 5) -> list[dict]:
        """Get recent summaries for a session."""

    # ── Preferences ──

    @abstractmethod
    async def get_preferences(self) -> dict:
        """Get user preferences dict."""

    @abstractmethod
    async def update_preferences(self, prefs: dict) -> None:
        """Merge prefs into stored preferences."""

    # ── Maintenance ──

    async def evict_expired(self) -> int:
        """Delete memories past their TTL. Returns count deleted."""
        return 0

    async def evict_lfu(self, keep: int = 500) -> int:
        """Evict least-frequently-used memories beyond keep count."""
        return 0

    async def get_stats(self) -> dict:
        """Return storage statistics for observability."""
        return {}
