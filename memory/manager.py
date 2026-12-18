"""Memory manager — auto-save, search, session context assembly."""

import asyncio
import logging
import time
from memory.storage.base import StorageBackend

logger = logging.getLogger(__name__)


class MemoryManager:
    """Facade over StorageBackend with observability metrics and maintenance."""

    def __init__(self, storage: StorageBackend = None):
        self.storage = storage
        self.fact_store = None
        self._initialized = False
        self._init_lock = asyncio.Lock()
        # Observability counters
        self._search_count: int = 0
        self._search_total_ms: float = 0.0
        self._save_count: int = 0
        self._eviction_count: int = 0

    async def initialize(self) -> None:
        async with self._init_lock:
            if self._initialized:
                return
            if self.storage:
                await self.storage.initialize()
            self._initialized = True

    async def save_memory(
        self,
        content: str,
        category: str = "general",
        importance: int = 5,
        ttl_days: int = 0,
    ) -> int:
        """Save a new memory. Returns the memory ID."""
        if not self.storage:
            return -1
        await self.initialize()
        result = await self.storage.save_memory(content, category, importance, ttl_days)
        self._save_count += 1
        return result

    async def search_memories(self, query: str, limit: int = 5) -> list[dict]:
        """Search memories using full-text search. Tracks latency."""
        if not self.storage:
            return []
        await self.initialize()
        t0 = time.monotonic()
        results = await self.storage.search_memories(query, limit)
        elapsed_ms = (time.monotonic() - t0) * 1000
        self._search_count += 1
        self._search_total_ms += elapsed_ms
        return results

    async def get_relevant_context(self, query: str) -> str:
        """Get relevant memories + semantic facts formatted as context string."""
        lines = []

        # Semantic facts (if available)
        if self.fact_store:
            try:
                facts = await self.fact_store.search_facts(query, limit=5)
                if facts:
                    lines.append("Known facts:")
                    for f in facts:
                        lines.append(f"- {f['subject']} {f['predicate']} {f['object']}")
                        try:
                            await self.fact_store.bump_access(f["id"])
                        except Exception:
                            logger.debug("bump_access failed for fact %s", f.get("id"))
            except Exception as e:
                logger.debug(f"Fact search failed: {e}")

        # Episodic memories (existing FTS5 search)
        memories = await self.search_memories(query, limit=3)
        if memories:
            lines.append("Relevant memories:")
            for m in memories:
                lines.append(f"- [{m.get('category', 'general')}] {m['content']}")

        return "\n".join(lines)

    async def get_context_messages(self, session_id: str = "default") -> list[dict]:
        """Return last 20 messages formatted for LLM context."""
        if not self.storage:
            return []
        await self.initialize()
        return await self.storage.get_recent_messages(n=20, session_id=session_id)

    async def save_exchange(
        self, user_msg: str, assistant_msg: str, session_id: str = "default"
    ) -> None:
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

    # ── Maintenance ──

    async def run_eviction(self, max_memories: int = 500) -> dict:
        """Run TTL expiry + LFU eviction. Called from maintenance scheduler."""
        if not self.storage:
            return {}
        await self.initialize()
        expired = await self.storage.evict_expired()
        lfu = await self.storage.evict_lfu(keep=max_memories)
        total = expired + lfu
        self._eviction_count += total
        if total > 0:
            logger.info(f"Memory eviction: {expired} expired, {lfu} LFU")
        return {"expired": expired, "lfu_evicted": lfu}

    # ── Observability ──

    async def get_metrics(self) -> dict:
        """Return comprehensive memory system metrics."""
        metrics = {
            "search_count": self._search_count,
            "search_avg_ms": round(self._search_total_ms / self._search_count, 2)
            if self._search_count
            else 0,
            "save_count": self._save_count,
            "eviction_count": self._eviction_count,
        }

        # Storage-level stats
        if self.storage:
            try:
                metrics["storage"] = await self.storage.get_stats()
            except Exception as e:
                logger.debug(f"Failed to get storage stats: {e}")
                metrics["storage"] = {}

        # Fact store stats
        if self.fact_store:
            try:
                from memory.db import get_connection

                db = await get_connection()
                try:
                    cursor = await db.execute("SELECT COUNT(*) FROM semantic_facts")
                    metrics["facts_total"] = (await cursor.fetchone())[0]
                    cursor = await db.execute(
                        "SELECT COUNT(*) FROM semantic_facts WHERE pinned = 1"
                    )
                    metrics["facts_pinned"] = (await cursor.fetchone())[0]
                finally:
                    await db.close()
            except Exception:
                logger.debug("Failed to gather fact store metrics", exc_info=True)

        return metrics
