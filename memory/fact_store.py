"""Semantic fact storage with FTS5 full-text search."""

import logging
from memory.db import get_connection

logger = logging.getLogger(__name__)


class FactStore:
    """Structured fact storage: subject-predicate-object triples with FTS5 search."""

    def __init__(self, db_factory=None):
        self._db_factory = db_factory or get_connection

    async def store_fact(self, subject: str, predicate: str, obj: str,
                         confidence: float = 0.8, session_id: str = "") -> int:
        """Store or update a fact. Returns fact ID."""
        # Check for existing fact with same subject+predicate
        existing = await self._find_existing(subject, predicate)
        db = await self._db_factory()
        try:
            if existing:
                if existing["object"] == obj:
                    # Same fact — bump confidence
                    new_conf = min(1.0, existing["confidence"] + 0.1)
                    await db.execute(
                        "UPDATE semantic_facts SET confidence = ?, access_count = access_count + 1, "
                        "last_accessed = datetime('now'), updated_at = datetime('now') WHERE id = ?",
                        (new_conf, existing["id"]),
                    )
                    await db.commit()
                    return existing["id"]
                else:
                    # Conflicting fact — update value
                    await db.execute(
                        "UPDATE semantic_facts SET object = ?, confidence = ?, source_session = ?, "
                        "updated_at = datetime('now') WHERE id = ?",
                        (obj, confidence, session_id, existing["id"]),
                    )
                    await db.commit()
                    logger.info(f"Fact updated: {subject} {predicate}: '{existing['object']}' -> '{obj}'")
                    return existing["id"]
            else:
                cursor = await db.execute(
                    "INSERT INTO semantic_facts (subject, predicate, object, confidence, source_session) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (subject, predicate, obj, confidence, session_id),
                )
                await db.commit()
                return cursor.lastrowid
        finally:
            await db.close()

    async def search_facts(self, query: str, limit: int = 10) -> list[dict]:
        """FTS5 search across facts."""
        db = await self._db_factory()
        try:
            try:
                cursor = await db.execute(
                    "SELECT f.id, f.subject, f.predicate, f.object, f.confidence, "
                    "f.access_count, f.created_at "
                    "FROM semantic_facts f "
                    "JOIN semantic_facts_fts fts ON f.id = fts.rowid "
                    "WHERE semantic_facts_fts MATCH ? "
                    "ORDER BY f.confidence DESC, f.access_count DESC LIMIT ?",
                    (query, limit),
                )
            except Exception:
                # Fallback to LIKE
                like = f"%{query}%"
                cursor = await db.execute(
                    "SELECT id, subject, predicate, object, confidence, access_count, created_at "
                    "FROM semantic_facts "
                    "WHERE subject LIKE ? OR predicate LIKE ? OR object LIKE ? "
                    "ORDER BY confidence DESC LIMIT ?",
                    (like, like, like, limit),
                )
            rows = await cursor.fetchall()
            return [
                {"id": r[0], "subject": r[1], "predicate": r[2], "object": r[3],
                 "confidence": r[4], "access_count": r[5], "created_at": r[6]}
                for r in rows
            ]
        finally:
            await db.close()

    async def get_facts_about(self, subject: str) -> list[dict]:
        """Get all facts about a specific subject."""
        db = await self._db_factory()
        try:
            cursor = await db.execute(
                "SELECT id, subject, predicate, object, confidence, access_count, created_at "
                "FROM semantic_facts WHERE subject = ? AND (pinned = 1 OR confidence > 0.2) "
                "ORDER BY confidence DESC",
                (subject,),
            )
            rows = await cursor.fetchall()
            return [
                {"id": r[0], "subject": r[1], "predicate": r[2], "object": r[3],
                 "confidence": r[4], "access_count": r[5], "created_at": r[6]}
                for r in rows
            ]
        finally:
            await db.close()

    async def bump_access(self, fact_id: int) -> None:
        """Increment access count and update last_accessed."""
        db = await self._db_factory()
        try:
            await db.execute(
                "UPDATE semantic_facts SET access_count = access_count + 1, "
                "last_accessed = datetime('now') WHERE id = ?",
                (fact_id,),
            )
            await db.commit()
        finally:
            await db.close()

    async def _find_existing(self, subject: str, predicate: str) -> dict | None:
        """Find existing fact with same subject+predicate."""
        db = await self._db_factory()
        try:
            cursor = await db.execute(
                "SELECT id, subject, predicate, object, confidence FROM semantic_facts "
                "WHERE subject = ? AND predicate = ? AND (pinned = 1 OR confidence > 0.2) "
                "LIMIT 1",
                (subject, predicate),
            )
            row = await cursor.fetchone()
            if row:
                return {"id": row[0], "subject": row[1], "predicate": row[2],
                        "object": row[3], "confidence": row[4]}
            return None
        finally:
            await db.close()
