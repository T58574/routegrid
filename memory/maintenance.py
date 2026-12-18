"""Memory decay and eviction for fact freshness."""

import logging

from memory.db import get_connection

logger = logging.getLogger(__name__)


async def run_memory_maintenance(memory_manager=None) -> dict:
    """Daily memory hygiene: decay old facts, archive low-confidence, evict expired, cleanup.

    Args:
        memory_manager: Optional MemoryManager instance for TTL/LFU eviction.
    """
    db = await get_connection()
    counts = {}
    try:
        # ── Semantic facts decay ──
        cur = await db.execute(
            "UPDATE semantic_facts SET confidence = confidence * 0.9 "
            "WHERE pinned = 0 AND last_accessed < datetime('now', '-30 days') "
            "AND confidence > 0.1 AND last_accessed IS NOT NULL"
        )
        counts["decayed_facts"] = cur.rowcount

        cur = await db.execute(
            "UPDATE semantic_facts SET confidence = confidence * 0.9 "
            "WHERE pinned = 0 AND last_accessed IS NULL "
            "AND created_at < datetime('now', '-30 days') AND confidence > 0.1"
        )
        counts["decayed_new_facts"] = cur.rowcount

        cur = await db.execute(
            "DELETE FROM semantic_facts WHERE pinned = 0 AND confidence < 0.1"
        )
        counts["deleted_facts"] = cur.rowcount

        # ── Core memory decay ──
        cur = await db.execute(
            "UPDATE core_memory SET confidence = confidence * 0.95 "
            "WHERE pinned = 0 AND updated_at < datetime('now', '-60 days') "
            "AND confidence > 0.3"
        )
        counts["decayed_core"] = cur.rowcount

        await db.commit()
    finally:
        await db.close()

    # ── Memory TTL + LFU eviction ──
    if memory_manager:
        try:
            eviction = await memory_manager.run_eviction(max_memories=500)
            counts["expired_memories"] = eviction.get("expired", 0)
            counts["lfu_evicted"] = eviction.get("lfu_evicted", 0)
        except Exception as e:
            logger.warning(f"Memory eviction failed: {e}")

    total = sum(counts.values())
    if total > 0:
        logger.info(f"Memory maintenance: {counts}")
    return counts
