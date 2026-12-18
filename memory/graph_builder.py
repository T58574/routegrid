"""Graph builder — analyzes sessions and creates entity links for the knowledge graph."""
import json
import logging
from memory.db import get_connection, add_entity_link, _db_lock
from providers.base import TaskType, Message

logger = logging.getLogger(__name__)


async def build_session_links(session_id: str, sm, router, llm_gateway=None) -> None:
    """
    Called after a session name is generated. Creates entity links:
    - note_from_session: notes created during session timeframe
    - macro_used_in_session: macros whose trigger_phrase appears in session messages
    - shared_topic: LLM-detected topics linking sessions and notes
    """
    try:
        session = await sm.get_session(session_id)
        if not session:
            return

        session_created = session["created_at"]
        session_last = session["last_active"]

        await _link_notes_to_session(session_id, session_created, session_last)
        await _link_macros_to_session(session_id)
        await _link_shared_topics(session_id, session, router, llm_gateway)

    except Exception as e:
        logger.warning(f"Graph builder error for session {session_id}: {e}")


async def _link_notes_to_session(session_id: str, created_at: str, last_active: str) -> None:
    async with _db_lock:
        db = await get_connection()
        try:
            cursor = await db.execute(
                "SELECT id FROM notes WHERE created_at >= ? AND created_at <= datetime(?, '+5 minutes')",
                (created_at, last_active)
            )
            rows = await cursor.fetchall()
        finally:
            await db.close()

    for row in rows:
        await add_entity_link("session", session_id, "note", str(row[0]), "note_from_session")


async def _link_macros_to_session(session_id: str) -> None:
    async with _db_lock:
        db = await get_connection()
        try:
            cursor = await db.execute("SELECT id, trigger_phrase FROM macros WHERE active=1")
            macros = await cursor.fetchall()
            cursor = await db.execute(
                "SELECT content FROM session_messages WHERE session_id=? AND role='user'",
                (session_id,)
            )
            messages = await cursor.fetchall()
        finally:
            await db.close()

    combined = " ".join(row[0].lower() for row in messages)
    for macro in macros:
        trigger = macro[1]
        if trigger and trigger.lower() in combined:
            await add_entity_link("session", session_id, "macro", str(macro[0]), "macro_used_in_session")


async def _link_shared_topics(session_id: str, session: dict, router, llm_gateway) -> None:
    try:
        async with _db_lock:
            db = await get_connection()
            try:
                cursor = await db.execute(
                    "SELECT id, title FROM notes WHERE created_at >= ?",
                    (session.get("created_at", ""),)
                )
                notes = await cursor.fetchall()
            finally:
                await db.close()

        session_name = session.get("name") or "Unnamed session"
        note_titles = [row[1] for row in notes if row[1]]

        if not note_titles:
            return

        prompt = (
            f"Session: \"{session_name}\"\n"
            f"Notes: {json.dumps(note_titles, ensure_ascii=False)}\n\n"
            "List 1-5 common topics shared between the session and notes. "
            "Return ONLY a JSON array of short English topic strings, e.g. [\"python\", \"productivity\"]. "
            "No explanation, no markdown."
        )

        route = router.select_provider(TaskType.CHAT, prefer_light=True)
        if not route or llm_gateway is None:
            return
        provider, model = route
        messages = [Message(role="user", content=prompt)]
        result, _, _ = await llm_gateway.complete(
            messages,
            TaskType.CHAT,
            provider=provider,
            model=model,
            prefer_light=True,
            session_id=session_id,
            purpose="memory_graph_topics",
        )
        if result is None:
            return
        content = (result.content or "").strip()

        start = content.find("[")
        end = content.rfind("]") + 1
        if start == -1 or end == 0:
            return

        topics = json.loads(content[start:end])
        if not isinstance(topics, list):
            return

        for topic in topics[:5]:
            topic_id = topic.lower().replace(" ", "_")[:50]
            await add_entity_link("session", session_id, "topic", topic_id, "shared_topic")
            for note in notes:
                if note[1] and topic.lower() in note[1].lower():
                    await add_entity_link("note", str(note[0]), "topic", topic_id, "shared_topic")

    except Exception as e:
        logger.debug(f"shared_topic LLM step failed: {e}")
