import logging

logger = logging.getLogger(__name__)

INSTINCT_CONFIDENCE_THRESHOLD = 0.8
INSTINCT_MIN_FREQUENCY = 5


class InstinctEngine:
    """Analyzes confirmed habits and generates proactive suggestions for system prompt."""

    def __init__(self, habit_tracker):
        self._habits = habit_tracker

    async def get_instincts(self, current_context: str = "") -> list[str]:
        """Return relevant instinct strings based on current context and confirmed patterns."""
        patterns = await self._habits.get_confirmed_habits()
        instincts: list[str] = []
        ctx_lower = current_context.lower()

        for p in patterns:
            if p["frequency"] < INSTINCT_MIN_FREQUENCY:
                continue
            if p["confidence"] < INSTINCT_CONFIDENCE_THRESHOLD:
                continue

            ptype = p["pattern_type"]
            key = p["pattern_key"]
            data = p.get("pattern_data", {})

            if ptype == "tool_chain":
                chain = key.replace("chain_", "")
                instincts.append(f"Common tool sequence: {chain}")

            elif ptype == "task_pattern":
                task = data.get("task_type", "")
                tools = data.get("tools", [])
                if task and tools:
                    # Only suggest if context hints at this task type
                    if not ctx_lower or task.lower() in ctx_lower:
                        instincts.append(
                            f"For '{task}' tasks, effective tools: {', '.join(tools[:3])}"
                        )

            elif ptype == "topic_frequency":
                parts = key.split("_", 1)
                if len(parts) == 2:
                    slot, topic = parts
                    instincts.append(f"User often asks about {topic} in the {slot}")

        return instincts

    async def evolve_instincts(self):
        """Periodic maintenance: decay old patterns via analyze_patterns."""
        try:
            await self._habits.analyze_patterns()
            logger.debug("InstinctEngine: patterns evolved")
        except Exception as e:
            logger.warning("InstinctEngine.evolve_instincts failed: %s", e)
