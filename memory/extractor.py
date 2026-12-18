"""LLM-based fact extraction from conversations."""

import json
import logging
import time
from providers.base import TaskType

logger = logging.getLogger(__name__)

# Minimum interval between extraction calls (seconds)
_EXTRACTION_MIN_INTERVAL = 30
# Skip extraction if combined message length is below this
_EXTRACTION_MIN_CHARS = 60

EXTRACTION_PROMPT = """Analyze this conversation exchange and extract factual information worth remembering long-term.

Categories to extract:
1. USER FACTS: preferences, personal info, skills, habits, opinions, name, location, work
2. WORLD FACTS: things learned about topics, tools, systems, projects
3. DECISIONS: choices made, configurations set, preferences established
4. GOALS: objectives mentioned, plans stated, deadlines

For each fact, provide:
- subject: who/what (e.g. "user", "nexus", "project_name", topic)
- predicate: relationship (e.g. "prefers", "works_on", "lives_in", "is_named", "uses")
- object: the value
- core_memory: true ONLY for key personal facts about the user (name, location, work, strong preferences)
- confidence: 0.5-1.0 (how certain)

Return JSON array. If nothing worth extracting, return [].
ONLY extract concrete facts, NOT conversation flow or tool actions.

User: {user_msg}
Assistant: {assistant_msg}"""


class MemoryExtractor:
    """Extracts structured facts from conversations using LLM."""

    def __init__(self, router, fact_store, core_memory, llm_gateway=None):
        self._router = router
        self._facts = fact_store
        self._core = core_memory
        self._llm_gateway = llm_gateway
        self._last_extraction: float = 0.0

    def set_llm_gateway(self, llm_gateway) -> None:
        self._llm_gateway = llm_gateway

    async def extract_from_exchange(self, user_msg: str, assistant_msg: str,
                                     session_id: str = "") -> int:
        """Extract facts from a single user-assistant exchange. Returns count of new facts."""
        # Throttle: skip if called too frequently
        now = time.monotonic()
        if now - self._last_extraction < _EXTRACTION_MIN_INTERVAL:
            return 0
        # Skip very short or tool-only exchanges
        if len(user_msg) + len(assistant_msg) < _EXTRACTION_MIN_CHARS:
            return 0
        self._last_extraction = now

        prompt = EXTRACTION_PROMPT.format(
            user_msg=user_msg[:1000],
            assistant_msg=assistant_msg[:1000],
        )

        try:
            route = self._router.select_provider(TaskType.CHAT, prefer_light=True)
            if not route or self._llm_gateway is None:
                return 0
            provider, model = route
            from providers.base import Message
            messages = [Message(role="user", content=prompt)]
            result, _, _ = await self._llm_gateway.complete(
                messages,
                TaskType.CHAT,
                provider=provider,
                model=model,
                prefer_light=True,
                session_id=session_id,
                purpose="memory_extract",
            )
            if not result or not result.content:
                return 0
            count = await self._resolve_and_store(result.content, session_id)
            # Log extraction to extraction_log table
            try:
                from memory.db import get_connection
                db = await get_connection()
                try:
                    await db.execute(
                        "INSERT OR IGNORE INTO extraction_log (session_id, facts_extracted) VALUES (?, ?)",
                        (session_id, count),
                    )
                    await db.commit()
                finally:
                    await db.close()
            except Exception:
                pass  # Non-critical logging
            return count
        except Exception as e:
            logger.warning(f"Memory extraction failed: {e}")
            return 0

    async def _resolve_and_store(self, llm_response: str, session_id: str) -> int:
        """Parse LLM response and store facts."""
        # Extract JSON from response (handle markdown code blocks)
        text = llm_response.strip()
        if text.startswith("```"):
            lines = text.split("\n")
            text = "\n".join(lines[1:-1] if lines[-1].startswith("```") else lines[1:])

        try:
            facts = json.loads(text)
        except json.JSONDecodeError:
            # Try to find JSON array in the response
            start = text.find("[")
            end = text.rfind("]")
            if start >= 0 and end > start:
                try:
                    facts = json.loads(text[start:end + 1])
                except json.JSONDecodeError:
                    return 0
            else:
                return 0

        if not isinstance(facts, list):
            return 0

        count = 0
        for fact in facts:
            if not isinstance(fact, dict):
                continue
            subject = fact.get("subject", "").strip().lower()
            predicate = fact.get("predicate", "").strip().lower()
            obj = fact.get("object", "").strip()
            confidence = float(fact.get("confidence", 0.8))
            is_core = fact.get("core_memory", False)

            if not subject or not predicate or not obj:
                continue

            # Store as semantic fact
            await self._facts.store_fact(subject, predicate, obj, confidence, session_id)
            count += 1

            # Also store in core memory if flagged
            if is_core and self._core:
                section = "user_profile"
                key = f"{predicate}"
                if subject != "user":
                    key = f"{subject}_{predicate}"
                await self._core.upsert(section, key, obj, confidence, "extracted")

        if count > 0:
            logger.info(f"Extracted {count} facts from exchange (session={session_id})")
        return count
