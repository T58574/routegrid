import json
import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone

import yaml

from memory.db import get_connection
from providers.base import Message, TaskType

logger = logging.getLogger(__name__)

_FRUSTRATION_RU = ["не работает", "опять", "блин", "черт", "херня", "сломал", "ошибка опять", "почему не", "не могу"]
_FRUSTRATION_EN = ["broken", "wtf", "damn", "not working", "failed again", "why doesn't"]
_CELEBRATION = ["получилось", "работает!", "круто", "отлично", "nice", "perfect", "awesome", "наконец"]
_URGENCY = ["срочно", "быстро", "asap", "urgent", "скорее"]


@dataclass
class SentimentResult:
    valence: float = 0.0   # -1 to +1
    arousal: float = 0.0   # 0 to 1
    signals: list[str] = field(default_factory=list)


class SoulEngine:
    def __init__(self, db_factory=None, soul_yaml_path: str = "data/soul.yaml"):
        self._db_factory = db_factory or get_connection
        self._soul_yaml_path = soul_yaml_path
        self._soul_config: dict = {}
        self._relationship: dict = {}
        self._mood_trend: float = 3.0

    async def initialize(self):
        import asyncio

        def _read_yaml():
            with open(self._soul_yaml_path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}

        self._soul_config = await asyncio.to_thread(_read_yaml)

        db = await self._db_factory()
        try:
            cursor = await db.execute("SELECT * FROM relationship_state WHERE id = 1")
            row = await cursor.fetchone()
            if row:
                cols = [d[0] for d in cursor.description]
                self._relationship = dict(zip(cols, row))
            else:
                self._relationship = {}
        finally:
            await db.close()

        self._mood_trend = await self.get_mood_trend(days=3)
        logger.info("SoulEngine initialized, mood_trend=%.2f, familiarity=%.3f",
                    self._mood_trend, self._relationship.get("familiarity", 0.0))

    def detect_sentiment(self, message: str, recent_msgs: list = None) -> SentimentResult:
        text = message.lower()
        valence = 0.0
        arousal = 0.0
        signals = []

        for phrase in _FRUSTRATION_RU:
            if phrase in text:
                valence -= 0.3
                signals.append(f"frustration_ru:{phrase}")
                break
        for phrase in _FRUSTRATION_EN:
            if phrase in text:
                valence -= 0.3
                signals.append(f"frustration_en:{phrase}")
                break
        for phrase in _CELEBRATION:
            if phrase in text:
                valence += 0.4
                signals.append(f"celebration:{phrase}")
                break
        for phrase in _URGENCY:
            if phrase in text:
                arousal += 0.4
                signals.append(f"urgency:{phrase}")
                break

        if message == message.upper() and len(message) > 5 and any(c.isalpha() for c in message):
            arousal += 0.3
            signals.append("all_caps")
        if message.count("!") >= 3:
            valence += 0.1 if valence >= 0 else 0
            arousal += 0.2
            signals.append("exclamation_burst")

        valence = max(-1.0, min(1.0, valence))
        arousal = max(0.0, min(1.0, arousal))
        return SentimentResult(valence=valence, arousal=arousal, signals=signals)

    def render_soul_block(self, sentiment: SentimentResult | None = None) -> str:
        identity = self._soul_config.get("identity", {})
        values = self._soul_config.get("values", [])
        comm = self._soul_config.get("communication", {})
        self_notes = self._soul_config.get("self_notes", [])
        familiarity = self._relationship.get("familiarity", 0.0)

        lines = ["<soul>"]
        lines.append(f"Identity: {identity.get('name', 'NEXUS')} — {identity.get('core_trait', '')}")

        if values:
            val_parts = []
            for v in values[:3]:
                if isinstance(v, dict):
                    val_parts.append(list(v.keys())[0])
            if val_parts:
                lines.append(f"Values: {', '.join(val_parts)}")

        style_parts = []
        if comm.get("directness", 0) > 0.7:
            style_parts.append("direct")
        if comm.get("verbosity", 1) < 0.5:
            style_parts.append("concise")
        if comm.get("humor", 0) > 0.3:
            style_parts.append("dry wit")
        if style_parts:
            lines.append(f"Style: {', '.join(style_parts)}")

        if self_notes:
            # Sanitize notes to prevent prompt injection via reflection output
            safe_notes = [n.replace("<", "").replace(">", "")[:200] for n in self_notes[-3:] if isinstance(n, str)]
            if safe_notes:
                lines.append(f"Notes: {'; '.join(safe_notes)}")

        if sentiment is not None:
            tone_hint = ""
            if sentiment.valence < -0.3:
                tone_hint = "User appears frustrated. Be more empathetic, skip humor, stay direct. Acknowledge difficulty briefly, then act."
            elif sentiment.valence > 0.5:
                tone_hint = "User is celebrating a success. Match energy briefly, then move on."
            elif sentiment.arousal > 0.7:
                tone_hint = "Urgent request. Be maximally concise and direct. Skip explanations."
            elif self._mood_trend < 2.5:
                tone_hint = "User's recent mood has been low. Be warmer."

            if tone_hint:
                lines.append(f"<tone>{tone_hint}</tone>")

        if familiarity > 0.3:
            trust = self._relationship.get("trust_level", 0.5)
            msgs = self._relationship.get("total_messages", 0)
            lines.append(f"<relationship>Familiarity: {familiarity:.2f}, Trust: {trust:.2f}, Messages: {msgs}</relationship>")

        lines.append("</soul>")
        return "\n".join(lines)

    async def update_relationship(self, event: str, data: dict = None):
        db = await self._db_factory()
        try:
            cursor = await db.execute("SELECT * FROM relationship_state WHERE id = 1")
            row = await cursor.fetchone()
            if not row:
                return
            cols = [d[0] for d in cursor.description]
            state = dict(zip(cols, row))

            if event == "message":
                state["total_messages"] = state.get("total_messages", 0) + 1
                state["interaction_count"] = state.get("interaction_count", 0) + 1
            elif event == "session_end":
                state["total_sessions"] = state.get("total_sessions", 0) + 1
                if data and "topics" in data:
                    try:
                        existing = json.loads(state.get("topics_json", "{}") or "{}")
                        for topic in data["topics"]:
                            existing[topic] = existing.get(topic, 0) + 1
                        state["topics_json"] = json.dumps(existing)
                    except (json.JSONDecodeError, TypeError):
                        pass
            elif event == "tool_success":
                trust = state.get("trust_level", 0.5) + 0.01
                state["trust_level"] = max(0.0, min(1.0, trust))
            elif event == "error":
                trust = state.get("trust_level", 0.5) - 0.005
                state["trust_level"] = max(0.0, min(1.0, trust))

            count = state.get("interaction_count", 0)
            state["familiarity"] = min(1.0, math.log(count + 1) / math.log(1000)) if count > 0 else 0.0
            state["updated_at"] = datetime.now(timezone.utc).isoformat()

            await db.execute(
                """UPDATE relationship_state SET
                   interaction_count=?, total_messages=?, total_sessions=?,
                   trust_level=?, familiarity=?, topics_json=?, updated_at=?
                   WHERE id=1""",
                (
                    state.get("interaction_count", 0),
                    state.get("total_messages", 0),
                    state.get("total_sessions", 0),
                    state.get("trust_level", 0.5),
                    state.get("familiarity", 0.0),
                    state.get("topics_json", "{}"),
                    state["updated_at"],
                ),
            )
            await db.commit()
            self._relationship = state
        finally:
            await db.close()

    async def get_mood_trend(self, days: int = 3) -> float:
        db = await self._db_factory()
        try:
            cursor = await db.execute(
                "SELECT score FROM mood_log ORDER BY created_at DESC LIMIT ?",
                (days,),
            )
            rows = await cursor.fetchall()
            if not rows:
                return 3.0
            return sum(r[0] for r in rows) / len(rows)
        finally:
            await db.close()

    async def reflect(self, router, day_summary: dict) -> list[str]:
        prompt = (
            "You are NEXUS performing nightly self-reflection. "
            "Review the day's stats and generate 1-3 concise observations about patterns, "
            "improvements, or user needs. Be specific, not generic. "
            "Format: one observation per line, no bullet points.\n\n"
            f"Day stats:\n"
            f"- Messages: {day_summary.get('message_count', 0)}\n"
            f"- Top topics: {', '.join(day_summary.get('top_topics', []))}\n"
            f"- Tools used: {', '.join(day_summary.get('tool_usage', []))}\n"
            f"- Mood trend: {day_summary.get('mood_trend', 3.0):.1f}/5\n"
            f"- Errors: {day_summary.get('errors', 0)}\n"
        )

        if not router:
            logger.warning("Soul reflection skipped: no router")
            return []
        route = router.select_provider(TaskType.CHAT, prefer_light=True)
        if not route:
            logger.warning("Soul reflection skipped: no provider available")
            return []
        provider, model = route
        observations = []
        try:
            messages = [Message(role="user", content=prompt)]
            result = await provider.complete(messages, model)
            raw = result.content.strip()
            observations = [line.strip()[:300] for line in raw.splitlines() if line.strip()][:3]
        except Exception as e:
            logger.warning("Soul reflection failed: %s", e)
            return []

        if observations:
            db = await self._db_factory()
            try:
                await db.execute(
                    "INSERT INTO soul_reflections (reflection_type, content) VALUES (?, ?)",
                    ("nightly", "\n".join(observations)),
                )
                await db.commit()
            finally:
                await db.close()

        return observations

    async def apply_reflections(self, observations: list[str]):
        if not observations:
            return

        def _write_yaml():
            with open(self._soul_yaml_path, "r", encoding="utf-8") as f:
                config = yaml.safe_load(f) or {}
            notes = config.get("self_notes", []) or []
            notes.extend(observations)
            config["self_notes"] = notes[-10:]
            config["last_reflection"] = datetime.now(timezone.utc).isoformat()
            with open(self._soul_yaml_path, "w", encoding="utf-8") as f:
                yaml.dump(config, f, allow_unicode=True, default_flow_style=False, sort_keys=False)
            return config

        import asyncio
        self._soul_config = await asyncio.to_thread(_write_yaml)

    def get_briefing_mood_hint(self) -> str:
        if self._mood_trend < 2.5:
            return "User's recent mood has been low. Make the briefing warmer and encouraging."
        if self._mood_trend > 4.0:
            return "User's been in great mood. Keep energy high."
        return ""
