"""Supabase (PostgreSQL) storage backend."""

import json
import logging

from memory.storage.base import StorageBackend

try:
    from supabase import create_client, Client
    SUPABASE_AVAILABLE = True
except ImportError:
    SUPABASE_AVAILABLE = False

logger = logging.getLogger(__name__)


class SupabaseBackend(StorageBackend):
    """Cloud storage backend using Supabase PostgreSQL."""

    def __init__(self, url: str, key: str):
        if not SUPABASE_AVAILABLE:
            raise ImportError("supabase-py is not installed. Run: pip install supabase")
        self.client: Client = create_client(url, key)
        self._initialized = False

    async def initialize(self) -> None:
        if self._initialized:
            return
        # Tables should be created via Supabase dashboard / migrations.
        # We just verify connectivity by doing a simple query.
        try:
            self.client.table("memories").select("id").limit(1).execute()
            self._initialized = True
            logger.info("Supabase backend initialized")
        except Exception as e:
            logger.error(f"Supabase initialization failed: {e}")
            raise

    # ── Memories ──

    async def save_memory(self, content: str, category: str = "general", importance: int = 5) -> int:
        result = self.client.table("memories").insert({
            "content": content,
            "category": category,
            "importance": importance,
        }).execute()
        return result.data[0]["id"]

    async def search_memories(self, query: str, limit: int = 5) -> list[dict]:
        # Use PostgreSQL full-text search with to_tsvector/plainto_tsquery
        try:
            result = self.client.rpc("search_memories", {
                "search_query": query,
                "result_limit": limit,
            }).execute()
            return [
                {
                    "id": r["id"],
                    "content": r["content"],
                    "category": r["category"],
                    "importance": r["importance"],
                    "created_at": r["created_at"],
                }
                for r in result.data
            ]
        except Exception:
            # Fallback: use ilike if RPC not available
            result = (
                self.client.table("memories")
                .select("id, content, category, importance, created_at")
                .ilike("content", f"%{query}%")
                .order("importance", desc=True)
                .limit(limit)
                .execute()
            )
            return result.data

    async def delete_memory(self, memory_id: int) -> bool:
        result = self.client.table("memories").delete().eq("id", memory_id).execute()
        return len(result.data) > 0

    # ── Conversations ──

    async def save_message(self, role: str, content: str, session_id: str = "default") -> None:
        self.client.table("conversations").insert({
            "role": role,
            "content": content,
            "session_id": session_id,
        }).execute()

    async def get_recent_messages(self, n: int = 20, session_id: str = "default") -> list[dict]:
        result = (
            self.client.table("conversations")
            .select("role, content, created_at")
            .eq("session_id", session_id)
            .order("id", desc=True)
            .limit(n)
            .execute()
        )
        rows = result.data
        rows.reverse()
        return [{"role": r["role"], "content": r["content"], "created_at": r["created_at"]} for r in rows]

    async def clear_session(self, session_id: str = "default") -> int:
        result = self.client.table("conversations").delete().eq("session_id", session_id).execute()
        return len(result.data)

    # ── Summaries ──

    async def save_summary(self, session_id: str, summary: str, msg_range: str = "") -> int:
        result = self.client.table("summaries").insert({
            "session_id": session_id,
            "summary": summary,
            "message_range": msg_range,
        }).execute()
        return result.data[0]["id"]

    async def get_summaries(self, session_id: str = "default", limit: int = 5) -> list[dict]:
        result = (
            self.client.table("summaries")
            .select("id, session_id, summary, message_range, created_at")
            .eq("session_id", session_id)
            .order("id", desc=True)
            .limit(limit)
            .execute()
        )
        rows = result.data
        rows.reverse()
        return [
            {
                "id": r["id"],
                "session_id": r["session_id"],
                "summary": r["summary"],
                "message_range": r["message_range"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    # ── Preferences ──

    async def get_preferences(self) -> dict:
        result = (
            self.client.table("user_preferences")
            .select("preferences")
            .eq("user_id", "default")
            .limit(1)
            .execute()
        )
        if result.data:
            prefs = result.data[0]["preferences"]
            return prefs if isinstance(prefs, dict) else json.loads(prefs)
        return {}

    async def update_preferences(self, prefs: dict) -> None:
        existing = await self.get_preferences()
        existing.update(prefs)
        self.client.table("user_preferences").upsert({
            "user_id": "default",
            "preferences": existing,
        }).execute()
