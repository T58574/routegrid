import asyncio
import logging
from memory.storage.base import StorageBackend

logger = logging.getLogger(__name__)


class MemoryManager:
    """Facade over StorageBackend — delegates all calls to the active backend."""

    def __init__(self, storage: StorageBackend = None):
        self.storage = storage
        self._initialized = False
        self._init_lock = asyncio.Lock()

    async def initialize(self) -> None:
        async with self._init_lock:
            if self._initialized:
                return
            if self.storage:
                await self.storage.initialize()
            self._initialized = True

    async def save_memory(self, content: str, category: str = "general", importance: int = 5) -> int:
        """Save a new memory. Returns the memory ID."""
        if not self.storage:
            return -1
        await self.initialize()
        return await self.storage.save_memory(content, category, importance)

    async def search_memories(self, query: str, limit: int = 5) -> list[dict]:
        """Search memories using full-text search."""
        if not self.storage:
            return []
        await self.initialize()
        return await self.storage.search_memories(query, limit)

    async def get_relevant_context(self, query: str) -> str:
        """Get relevant memories formatted as context string for the LLM."""
        memories = await self.search_memories(query, limit=3)
        if not memories:
            return ""
        lines = []
        for m in memories:
            lines.append(f"- [{m['category']}] {m['content']}")
        return "\n".join(lines)

    async def get_context_messages(self, session_id: str = "default") -> list[dict]:
        """Return last 20 messages formatted for LLM context."""
        if not self.storage:
            return []
        await self.initialize()
        return await self.storage.get_recent_messages(n=20, session_id=session_id)

    async def save_exchange(self, user_msg: str, assistant_msg: str, session_id: str = "default") -> None:
        """Save both user and assistant messages to the conversation DB."""
        if not self.storage:
            return
        await self.initialize()
        await self.storage.save_message("user", user_msg, session_id)
        await self.storage.save_message("assistant", assistant_msg, session_id)

    async def clear_context(self, session_id: str = "default") -> int:
        """Clear conversation context for a session."""
        if not self.storage:
            return 0
        await self.initialize()
        return await self.storage.clear_session(session_id)

    async def auto_save(self, user_msg: str, assistant_msg: str) -> None:
        """Auto-save conversation to DB for future reference."""
        await self.save_exchange(
            user_msg if isinstance(user_msg, str) else str(user_msg),
            assistant_msg,
        )

    async def delete_memory(self, memory_id: int) -> bool:
        """Delete a memory by ID."""
        if not self.storage:
            return False
        await self.initialize()
        return await self.storage.delete_memory(memory_id)
