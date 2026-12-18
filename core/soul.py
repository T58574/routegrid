"""Soul engine — personality, sentiment, relationship tracking, self-reflection."""

import json
import logging
import math
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from memory.db import get_connection
from providers.base import Message, TaskType

logger = logging.getLogger(__name__)

_FRUSTRATION_RU = [
    "не работает",
    "опять",
    "блин",
    "черт",
    "херня",
    "сломал",
    "ошибка опять",
    "почему не",
    "не могу",
]
_FRUSTRATION_EN = [
    "broken",
    "wtf",
    "damn",
    "not working",
    "failed again",
    "why doesn't",
]
_CELEBRATION = [
    "получилось",
    "работает!",
    "круто",
    "отлично",
    "nice",
    "perfect",
    "awesome",
    "наконец",
]
_URGENCY = ["срочно", "быстро", "asap", "urgent", "скорее"]

# Required top-level sections for SOUL v2 validation
_REQUIRED_SECTIONS_V2 = [
    "mission",
    "identity",
    "core_principles",
    "communication",
    "boundaries",
    "self_evolution",
]


class SoulValidationError(Exception):
    """Raised when SOUL.yaml fails structural validation."""


@dataclass
class SentimentResult:
    valence: float = 0.0  # -1 to +1
    arousal: float = 0.0  # 0 to 1
    signals: list[str] = field(default_factory=list)


def validate_soul_config(config: dict) -> None:
    """Validate SOUL.yaml v2 structure. Raises SoulValidationError on problems."""
    if not isinstance(config, dict):
        raise SoulValidationError("SOUL config must be a YAML mapping")

    version = config.get("version")
    if version is None:
        raise SoulValidationError("Missing 'version' field")

    if version >= 2:
        for section in _REQUIRED_SECTIONS_V2:
            if section not in config:
                raise SoulValidationError(f"Missing required section: '{section}'")

        # Validate identity structure
        identity = config.get("identity", {})
        if not isinstance(identity, dict):
            raise SoulValidationError("'identity' must be a mapping")
        for key in ("name", "role", "core_trait"):
            if key not in identity:
                raise SoulValidationError(f"'identity' missing required key: '{key}'")

        # Validate core_principles is a list with priority ordering
        principles = config.get("core_principles", [])
        if not isinstance(principles, list) or len(principles) == 0:
            raise SoulValidationError("'core_principles' must be a non-empty list")

        # Validate communication params are floats in [0, 1]
        comm = config.get("communication", {})
        for param in ("formality", "verbosity", "humor", "empathy", "directness"):
            val = comm.get(param)
            if val is not None and not (0.0 <= float(val) <= 1.0):
                raise SoulValidationError(
                    f"communication.{param} must be in [0.0, 1.0], got {val}"
                )

        # Validate self_evolution has reflection_schedule
        evolution = config.get("self_evolution", {})
        if isinstance(evolution, dict) and "reflection_schedule" not in evolution:
            raise SoulValidationError("'self_evolution' missing 'reflection_schedule'")

    logger.info("SOUL v%s validation passed", version)


class SoulEngine:
    def __init__(self, db_factory=None, soul_yaml_path: str = "data/soul.yaml"):
        self._db_factory = db_factory or get_connection
        self._soul_yaml_path = soul_yaml_path
        self._soul_config: dict = {}
        self._relationship: dict = {}
        self._version: int = 1
        self._llm_gateway = None

    def set_llm_gateway(self, llm_gateway) -> None:
        self._llm_gateway = llm_gateway

    async def initialize(self):
        import asyncio

        def _read_and_validate():
            with open(self._soul_yaml_path, "r", encoding="utf-8") as f:
                config = yaml.safe_load(f) or {}
            validate_soul_config(config)
            return config

        try:
            self._soul_config = await asyncio.to_thread(_read_and_validate)
        except SoulValidationError as e:
            logger.error("Invalid SOUL.yaml: %s", e)
            raise
        except Exception as e:
            logger.error("Failed to load SOUL.yaml: %s", e)
            raise

        self._version = self._soul_config.get("version", 1)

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

        logger.info(
            "SoulEngine initialized (v%d), familiarity=%.3f",
            self._version,
            self._relationship.get("familiarity", 0.0),
        )

    @property
    def version(self) -> int:
        return self._version

    @property
    def config(self) -> dict:
        return self._soul_config

    def detect_sentiment(
        self, message: str, recent_msgs: list = None
    ) -> SentimentResult:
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

        if (
            message == message.upper()
            and len(message) > 5
            and any(c.isalpha() for c in message)
        ):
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
        """Render soul context block for system prompt injection. Supports v1 and v2."""
        identity = self._soul_config.get("identity", {})
        comm = self._soul_config.get("communication", {})
        self_notes = self._soul_config.get("self_notes", [])
        familiarity = self._relationship.get("familiarity", 0.0)

        lines = ["<soul>"]

        # Identity line — v2 includes archetype
        archetype = identity.get("archetype", "")
        core_trait = identity.get("core_trait", "")
        name = identity.get("name", "NEXUS")
        lines.append(f"Identity: {name} — {core_trait}")
        if archetype and self._version >= 2:
            lines.append(f"Archetype: {archetype}")

        # Core principles (v2) or values (v1)
        if self._version >= 2:
            principles = self._soul_config.get("core_principles", [])
            if principles:
                principle_parts = []
                for p in sorted(principles, key=lambda x: x.get("priority", 99))[:4]:
                    principle_parts.append(p.get("name", ""))
                lines.append(f"Principles: {', '.join(principle_parts)}")
        else:
            values = self._soul_config.get("values", [])
            if values:
                val_parts = []
                for v in values[:3]:
                    if isinstance(v, dict):
                        val_parts.append(list(v.keys())[0])
                if val_parts:
                    lines.append(f"Values: {', '.join(val_parts)}")

        # Communication style — rendered from v2 numeric params
        style_parts = []
        if comm.get("directness", 0) > 0.7:
            style_parts.append("direct")
        if comm.get("verbosity", 1) < 0.3:
            style_parts.append("ultra-concise")
        elif comm.get("verbosity", 1) < 0.5:
            style_parts.append("concise")
        if comm.get("humor", 0) > 0.3:
            style_parts.append("dry wit")
        elif comm.get("humor", 0) > 0.1:
            style_parts.append("subtle humor")
        if comm.get("formality", 0) > 0.7:
            style_parts.append("formal")
        if comm.get("empathy", 0) > 0.4:
            style_parts.append("empathetic")
        if style_parts:
            lines.append(f"Style: {', '.join(style_parts)}")

        # Working philosophy (v2) — ReAct loop rule
        if self._version >= 2:
            philosophy = self._soul_config.get("working_philosophy", {})
            rule = philosophy.get("rule", "")
            if rule:
                lines.append(f"Rule: {rule}")

        # Language directive
        lang = comm.get("language", "")
        if lang:
            lines.append(f"Language: {lang}")

        # Boundaries (v2)
        if self._version >= 2:
            boundaries = self._soul_config.get("boundaries", [])
            if boundaries:
                boundary_str = "; ".join(
                    b[:80] for b in boundaries[:4] if isinstance(b, str)
                )
                lines.append(f"Boundaries: {boundary_str}")

        # Safety confirmation protocol (v2)
        if self._version >= 2:
            safety = self._soul_config.get("safety_confirmation_protocol", [])
            if safety:
                lines.append(f"<safety>{safety[0]}</safety>")

        # Self notes
        if self_notes:
            safe_notes = [
                n.replace("<", "").replace(">", "")[:200]
                for n in self_notes[-3:]
                if isinstance(n, str)
            ]
            if safe_notes:
                lines.append(f"Notes: {'; '.join(safe_notes)}")

        # Tone adaptation from sentiment
        if sentiment is not None:
            tone_hint = ""
            if sentiment.valence < -0.3:
                tone_hint = "User appears frustrated. Be more empathetic, skip humor, stay direct. Acknowledge difficulty briefly, then act."
            elif sentiment.valence > 0.5:
                tone_hint = (
                    "User is celebrating a success. Match energy briefly, then move on."
                )
            elif sentiment.arousal > 0.7:
                tone_hint = "Urgent request. Be maximally concise and direct. Skip explanations."

            if tone_hint:
                lines.append(f"<tone>{tone_hint}</tone>")

        # Relationship context
        if familiarity > 0.3:
            trust = self._relationship.get("trust_level", 0.5)
            msgs = self._relationship.get("total_messages", 0)
            lines.append(
                f"<relationship>Familiarity: {familiarity:.2f}, Trust: {trust:.2f}, Messages: {msgs}</relationship>"
            )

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
            state["familiarity"] = (
                min(1.0, math.log(count + 1) / math.log(1000)) if count > 0 else 0.0
            )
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

    def should_reflect(self, interval_days: int = 7) -> bool:
        """Check if enough time has passed since last reflection (v2: 7 days)."""
        last = self._soul_config.get("last_reflection")
        if not last:
            return True
        try:
            last_dt = datetime.fromisoformat(last)
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=timezone.utc)
            return datetime.now(timezone.utc) - last_dt > timedelta(days=interval_days)
        except (ValueError, TypeError):
            return True

    async def reflect(self, router, day_summary: dict) -> list[str]:
        # v2: Include working philosophy and boundaries in reflection prompt
        extra_context = ""
        if self._version >= 2:
            boundaries = self._soul_config.get("boundaries", [])
            philosophy = self._soul_config.get("working_philosophy", {})
            extra_context = (
                f"\nSOUL boundaries: {'; '.join(boundaries[:4])}\n"
                f"Working rule: {philosophy.get('rule', '')}\n"
                "Check if actual behavior aligns with these constraints. "
                "Flag any mismatches.\n"
            )

        prompt = (
            "You are NEXUS performing self-reflection. "
            "Review the stats and generate 1-3 concise observations about patterns, "
            "improvements, or user needs. Be specific, not generic. "
            "Format: one observation per line, no bullet points.\n\n"
            f"Day stats:\n"
            f"- Messages: {day_summary.get('message_count', 0)}\n"
            f"- Top topics: {', '.join(day_summary.get('top_topics', []))}\n"
            f"- Tools used: {', '.join(day_summary.get('tool_usage', []))}\n"
            f"- Mood trend: {day_summary.get('mood_trend', 3.0):.1f}/5\n"
            f"- Errors: {day_summary.get('errors', 0)}\n"
            f"{extra_context}"
        )

        if not router:
            logger.warning("Soul reflection skipped: no router")
            return []
        route = router.select_provider(TaskType.CHAT, prefer_light=True)
        if not route:
            logger.warning("Soul reflection skipped: no provider available")
            return []
        if self._llm_gateway is None:
            logger.warning("Soul reflection skipped: no llm gateway")
            return []
        provider, model = route
        observations = []
        try:
            messages = [Message(role="user", content=prompt)]
            result, _, _ = await self._llm_gateway.complete(
                messages,
                TaskType.CHAT,
                provider=provider,
                model=model,
                prefer_light=True,
                purpose="soul_reflect",
            )
            if result is None:
                return []
            raw = result.content.strip()
            observations = [
                line.strip()[:300] for line in raw.splitlines() if line.strip()
            ][:3]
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
                yaml.dump(
                    config,
                    f,
                    allow_unicode=True,
                    default_flow_style=False,
                    sort_keys=False,
                )
            return config

        import asyncio

        self._soul_config = await asyncio.to_thread(_write_yaml)

    def backup_soul(self) -> str:
        """Create a timestamped backup of the current soul.yaml. Returns backup path."""
        src = Path(self._soul_yaml_path)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = src.parent / f"soul_backup_{ts}.yaml"
        shutil.copy2(src, backup_path)
        logger.info("Soul backup created: %s", backup_path)
        return str(backup_path)

    def rollback_soul(self, backup_path: str) -> None:
        """Restore soul.yaml from a backup file."""
        shutil.copy2(backup_path, self._soul_yaml_path)
        with open(self._soul_yaml_path, "r", encoding="utf-8") as f:
            self._soul_config = yaml.safe_load(f) or {}
        self._version = self._soul_config.get("version", 1)
        logger.info("Soul rolled back from: %s", backup_path)

    def get_communication_params(self) -> dict:
        """Return current communication parameters for prompt template injection."""
        comm = self._soul_config.get("communication", {})
        return {
            "formality": comm.get("formality", 0.6),
            "verbosity": comm.get("verbosity", 0.3),
            "humor": comm.get("humor", 0.4),
            "empathy": comm.get("empathy", 0.5),
            "directness": comm.get("directness", 0.9),
            "language": comm.get(
                "language", "Russian for user-facing, English for internal"
            ),
        }

    def get_safety_protocol(self) -> list[str]:
        """Return safety confirmation protocol rules (v2)."""
        return self._soul_config.get("safety_confirmation_protocol", [])
