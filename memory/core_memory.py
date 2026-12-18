"""Persistent key-value core memory with LLM access."""

import logging
from memory.db import get_connection

logger = logging.getLogger(__name__)

MAX_ENTRIES = {
    "user_profile": 25,
    "agent_persona": 10,
    "current_goals": 5,
}
VALID_SECTIONS = set(MAX_ENTRIES.keys())


class CoreMemoryManager:
    """Manages always-in-context core memory (user profile, persona, goals).

    Inspired by MemGPT/Letta: agent has writable core memory that's always
    injected into the system prompt. The agent can actively decide what to remember.
    """

    def __init__(self, db_factory=None):
        self._db_factory = db_factory or get_connection
        self._cache: dict[str, list[dict]] = {s: [] for s in VALID_SECTIONS}

    async def initialize(self) -> None:
        db = await self._db_factory()
        try:
            cursor = await db.execute(
                "SELECT section, key, value, confidence, source, pinned, created_at, updated_at "
                "FROM core_memory WHERE section IN (?, ?, ?) ORDER BY created_at",
                tuple(VALID_SECTIONS),
            )
            rows = await cursor.fetchall()
            for s in VALID_SECTIONS:
                self._cache[s] = []
            for row in rows:
                entry = {
                    "section": row[0],
                    "key": row[1],
                    "value": row[2],
                    "confidence": row[3],
                    "source": row[4],
                    "pinned": row[5],
                    "created_at": row[6],
                    "updated_at": row[7],
                }
                self._cache[row[0]].append(entry)
        finally:
            await db.close()
        logger.info(
            f"Core memory loaded: {sum(len(v) for v in self._cache.values())} entries"
        )

    def get_context_string(self, max_chars: int = 0) -> str:
        """Build context string. If max_chars > 0, truncate to stay within budget."""
        lines = []
        for section in VALID_SECTIONS:
            entries = self._cache.get(section, [])
            if not entries:
                continue
            header = section.replace("_", " ").title()
            lines.append(f"[{header}]")
            for e in entries:
                pin = " (pinned)" if e.get("pinned") else ""
                lines.append(f"- {e['key']}: {e['value']}{pin}")
        result = "\n".join(lines) if lines else ""
        if max_chars > 0 and len(result) > max_chars:
            result = result[:max_chars] + "\n... [truncated]"
        return result

    async def upsert(
        self,
        section: str,
        key: str,
        value: str,
        confidence: float = 1.0,
        source: str = "extracted",
    ) -> str:
        if section not in VALID_SECTIONS:
            return f"Invalid section '{section}'. Use: {', '.join(VALID_SECTIONS)}"
        if not key or not value:
            return "Key and value are required."

        # Evict BEFORE insert to stay within limits (avoids momentary overflow)
        section_entries = [e for e in self._cache.get(section, []) if e["key"] != key]
        if len(section_entries) >= MAX_ENTRIES[section]:
            candidates = [e for e in section_entries if not e.get("pinned")]
            if candidates:
                victim = min(candidates, key=lambda e: e["confidence"])
                await self.delete(section, victim["key"])

        db = await self._db_factory()
        try:
            await db.execute(
                """INSERT INTO core_memory (section, key, value, confidence, source, updated_at)
                   VALUES (?, ?, ?, ?, ?, datetime('now'))
                   ON CONFLICT(section, key) DO UPDATE SET
                       value = excluded.value,
                       confidence = excluded.confidence,
                       source = excluded.source,
                       updated_at = datetime('now')""",
                (section, key, value, confidence, source),
            )
            await db.commit()
        finally:
            await db.close()

        # Refresh cache
        await self._reload_section(section)
        return f"Remembered: [{section}] {key} = {value}"

    async def delete(self, section: str, key: str) -> str:
        if section not in VALID_SECTIONS:
            return f"Invalid section '{section}'."
        db = await self._db_factory()
        try:
            cursor = await db.execute(
                "DELETE FROM core_memory WHERE section = ? AND key = ?",
                (section, key),
            )
            await db.commit()
            if cursor.rowcount == 0:
                return f"Not found: [{section}] {key}"
        finally:
            await db.close()
        await self._reload_section(section)
        return f"Forgot: [{section}] {key}"

    async def get_section(self, section: str) -> list[dict]:
        return list(self._cache.get(section, []))

    async def get_all(self) -> dict[str, list[dict]]:
        return {s: list(entries) for s, entries in self._cache.items()}

    async def pin(self, section: str, key: str, pinned: bool = True) -> str:
        db = await self._db_factory()
        try:
            await db.execute(
                "UPDATE core_memory SET pinned = ? WHERE section = ? AND key = ?",
                (1 if pinned else 0, section, key),
            )
            await db.commit()
        finally:
            await db.close()
        await self._reload_section(section)
        return f"{'Pinned' if pinned else 'Unpinned'}: [{section}] {key}"

    async def _reload_section(self, section: str) -> None:
        db = await self._db_factory()
        try:
            cursor = await db.execute(
                "SELECT section, key, value, confidence, source, pinned, created_at, updated_at "
                "FROM core_memory WHERE section = ? ORDER BY created_at",
                (section,),
            )
            rows = await cursor.fetchall()
            self._cache[section] = [
                {
                    "section": r[0],
                    "key": r[1],
                    "value": r[2],
                    "confidence": r[3],
                    "source": r[4],
                    "pinned": r[5],
                    "created_at": r[6],
                    "updated_at": r[7],
                }
                for r in rows
            ]
        finally:
            await db.close()
