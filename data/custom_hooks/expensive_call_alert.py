"""Custom hook: alert on expensive LLM calls (>$0.05 per call)."""

from core.hooks import BaseHook, HookEvent, HookResult

import logging

logger = logging.getLogger(__name__)


class Hook(BaseHook):
    name = "expensive_call_alert"
    event = HookEvent.POST_LLM_CALL

    COST_THRESHOLD = 0.05  # $0.05 per single call

    async def execute(self, context: dict) -> HookResult:
        cost = context.get("cost_usd", 0.0)
        if cost > self.COST_THRESHOLD:
            provider = context.get("provider", "?")
            model = context.get("model", "?")
            tokens = context.get("input_tokens", 0) + context.get("output_tokens", 0)
            logger.warning(
                "Expensive LLM call: $%.3f on %s/%s (%d tokens)",
                cost,
                provider,
                model,
                tokens,
            )
            return HookResult(
                message=f"Expensive call: ${cost:.3f} on {provider}/{model}"
            )
        return HookResult()
