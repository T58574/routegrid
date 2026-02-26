import json
import logging
from datetime import datetime, timezone

from memory.db import get_connection

logger = logging.getLogger(__name__)

CONFIDENCE_THRESHOLD = 10  # occurrences to reach confidence=1.0
DECAY_DAYS = 14
DELETE_DAYS = 30
DELETE_MIN_FREQ = 3


class HabitTracker:
    def __init__(self, db_factory=None):
        self._db_factory = db_factory or get_connection
        self._cache: dict[str, dict] = {}  # pattern_key -> row dict

    async def initialize(self):
        """Load existing patterns from DB into cache."""
        db = await self._db_factory()
        try:
            cursor = await db.execute(
                "SELECT pattern_type, pattern_key, pattern_data, frequency, confidence, last_seen "
                "FROM user_patterns"
            )
            rows = await cursor.fetchall()
            for row in rows:
                self._cache[row[1]] = {
                    "pattern_type": row[0],
                    "pattern_key": row[1],
                    "pattern_data": json.loads(row[2]),
                    "frequency": row[3],
                    "confidence": row[4],
                    "last_seen": row[5],
                }
        finally:
            await db.close()
        logger.info("HabitTracker loaded %d patterns", len(self._cache))

    async def track_interaction(self, text: str, tool_calls: list[str]):
        """Called on every user message. Extracts and stores patterns."""
        hour = datetime.now().hour
        time_slot = self._get_time_slot(hour)

        await self._update_pattern("time_activity", f"{time_slot}_active", {"hour": hour})

        topics = self._extract_topics(text)
        for topic in topics:
            await self._update_pattern(
                "topic_frequency",
                f"{time_slot}_{topic}",
                {"query": text[:100]},
            )

        for tool in tool_calls:
            tool_name = tool.split("(")[0] if "(" in tool else tool
            await self._update_pattern("tool_usage", f"frequent_{tool_name}", {})

    async def _update_pattern(self, pattern_type: str, pattern_key: str, data: dict):
        """Increment pattern counter. Recalculate confidence."""
        now = datetime.now(timezone.utc).isoformat()

        cached = self._cache.get(pattern_key)
        if cached:
            new_freq = cached["frequency"] + 1
            new_conf = min(1.0, new_freq / CONFIDENCE_THRESHOLD)
            cached["frequency"] = new_freq
            cached["confidence"] = new_conf
            cached["last_seen"] = now
            cached["pattern_data"] = data
        else:
            cached = {
                "pattern_type": pattern_type,
                "pattern_key": pattern_key,
                "pattern_data": data,
                "frequency": 1,
                "confidence": min(1.0, 1 / CONFIDENCE_THRESHOLD),
                "last_seen": now,
            }
            self._cache[pattern_key] = cached

        db = await self._db_factory()
        try:
            cursor = await db.execute(
                "SELECT id FROM user_patterns WHERE pattern_key = ?", (pattern_key,)
            )
            row = await cursor.fetchone()
            if row:
                await db.execute(
                    """
                    UPDATE user_patterns
                    SET frequency = ?, confidence = ?, last_seen = ?, pattern_data = ?
                    WHERE pattern_key = ?
                    """,
                    (
                        cached["frequency"],
                        cached["confidence"],
                        now,
                        json.dumps(data),
                        pattern_key,
                    ),
                )
            else:
                await db.execute(
                    """
                    INSERT INTO user_patterns (pattern_type, pattern_key, pattern_data, frequency, confidence, last_seen)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pattern_type,
                        pattern_key,
                        json.dumps(data),
                        cached["frequency"],
                        cached["confidence"],
                        now,
                    ),
                )
            await db.commit()
        finally:
            await db.close()

    def _get_time_slot(self, hour: int) -> str:
        if 5 <= hour < 12:
            return "morning"
        if 12 <= hour < 17:
            return "afternoon"
        if 17 <= hour < 22:
            return "evening"
        return "night"

    def _extract_topics(self, text: str) -> list[str]:
        topics = []
        text_lower = text.lower()
        topic_keywords = {
            "crypto": ["крипт", "биткоин", "btc", "eth", "курс", "crypto", "bitcoin"],
            "weather": ["погод", "weather", "температур"],
            "code": ["код", "скрипт", "програм", "code", "script", "bug", "баг"],
            "system": ["систем", "cpu", "ram", "диск", "память", "процесс"],
            "web": ["поиск", "найди", "search", "сайт", "ссылк"],
            "files": ["файл", "папк", "file", "folder", "директор"],
            "news": ["новост", "news"],
            "notes": ["заметк", "задач", "напомн", "note", "todo", "remind"],
        }
        for topic, keywords in topic_keywords.items():
            if any(kw in text_lower for kw in keywords):
                topics.append(topic)
        return topics or ["general"]

    async def get_confirmed_habits(self) -> list[dict]:
        """Return patterns with confidence > 0.7."""
        return [p for p in self._cache.values() if p["confidence"] > 0.7]

    async def get_habits_context(self) -> str:
        """Format confirmed habits for system prompt injection."""
        habits = await self.get_confirmed_habits()
        if not habits:
            return ""

        lines = []
        for h in habits:
            ptype = h["pattern_type"]
            key = h["pattern_key"]

            if ptype == "time_activity":
                slot = key.replace("_active", "")
                lines.append(f"User is typically active in the {slot}.")
            elif ptype == "topic_frequency":
                parts = key.split("_", 1)
                if len(parts) == 2:
                    slot, topic = parts
                    lines.append(f"User frequently asks about {topic} in the {slot}.")
            elif ptype == "tool_usage":
                tool = key.replace("frequent_", "")
                lines.append(f"User frequently uses the {tool} tool.")

        if not lines:
            return ""
        return "User habits:\n" + "\n".join(f"- {l}" for l in lines)

    async def analyze_patterns(self):
        """Decay old patterns; delete stale low-frequency ones."""
        db = await self._db_factory()
        try:
            # Decay: not seen in 14 days → confidence *= 0.8
            await db.execute(
                """
                UPDATE user_patterns
                SET confidence = confidence * 0.8
                WHERE julianday('now') - julianday(last_seen) > ?
                """,
                (DECAY_DAYS,),
            )
            # Delete: frequency < 3 AND last_seen > 30 days
            await db.execute(
                """
                DELETE FROM user_patterns
                WHERE frequency < ? AND julianday('now') - julianday(last_seen) > ?
                """,
                (DELETE_MIN_FREQ, DELETE_DAYS),
            )
            await db.commit()
        finally:
            await db.close()

        # Refresh cache from DB
        await self.initialize()

    async def suggest_automation(self) -> list[dict]:
        """Return actionable automation suggestions based on confirmed habits."""
        habits = await self.get_confirmed_habits()
        suggestions = []

        PATTERN_MAP = [
            (
                "morning_crypto",
                "topic_frequency",
                "Ты часто спрашиваешь курс крипты по утрам. Включить мониторинг крипты?",
                "enable_monitor",
                "crypto",
            ),
            (
                "morning_weather",
                "topic_frequency",
                "Ты часто проверяешь погоду по утрам. Добавить погоду в утренний брифинг?",
                "enable_briefing_section",
                "weather",
            ),
            (
                "evening_news",
                "topic_frequency",
                "Ты часто проверяешь новости по вечерам. Включить мониторинг новостей?",
                "enable_monitor",
                "news",
            ),
            (
                "frequent_shell_sysinfo",
                "tool_usage",
                "Ты часто проверяешь состояние системы. Включить мониторинг здоровья системы?",
                "enable_monitor",
                "system",
            ),
            (
                "morning_notes",
                "topic_frequency",
                "Ты часто проверяешь заметки и задачи по утрам. Включить задачи в утренний брифинг?",
                "enable_briefing_section",
                "notes",
            ),
            (
                "morning_web",
                "topic_frequency",
                "Ты часто ищешь что-то в интернете по утрам. Предложить добавить веб-дайджест в брифинг?",
                "suggest_tool",
                "web_search",
            ),
            (
                "evening_crypto",
                "topic_frequency",
                "Ты часто проверяешь курс крипты по вечерам. Включить вечерный мониторинг крипты?",
                "enable_monitor",
                "crypto",
            ),
            (
                "frequent_web_search",
                "tool_usage",
                "Ты часто используешь веб-поиск. Подключить агрегатор новостей Hacker News?",
                "suggest_tool",
                "hackernews",
            ),
        ]

        for pattern_key, pattern_type, message, action, monitor_type in PATTERN_MAP:
            for h in habits:
                if h["pattern_type"] == pattern_type and pattern_key in h["pattern_key"]:
                    suggestions.append({"message": message, "action": action, "monitor_type": monitor_type})
                    break

        return suggestions
