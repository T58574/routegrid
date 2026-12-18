"""RUGAD engine - subconscious preflight, safety framing, and leverage hints."""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from difflib import SequenceMatcher

import yaml

logger = logging.getLogger(__name__)

_REQUIRED_TOP_LEVEL = ["identity", "mission", "operating_rules"]


class RugadValidationError(Exception):
    """Raised when rugad.yaml is missing required structure."""


@dataclass
class RugadSignal:
    kind: str
    severity: str
    message: str
    evidence: list[str] = field(default_factory=list)


@dataclass
class RugadAnalysis:
    mode: str = "calm"
    signals: list[RugadSignal] = field(default_factory=list)
    suggestions: list[str] = field(default_factory=list)
    timestamp: str = ""

    def to_dict(self) -> dict:
        payload = asdict(self)
        payload["signals"] = [asdict(signal) for signal in self.signals]
        return payload


def validate_rugad_config(config: dict) -> None:
    """Validate minimum rugad.yaml structure."""
    if not isinstance(config, dict):
        raise RugadValidationError("RUGAD config must be a YAML mapping")

    for key in _REQUIRED_TOP_LEVEL:
        if key not in config:
            raise RugadValidationError(f"Missing required section: '{key}'")

    identity = config.get("identity", {})
    if not isinstance(identity, dict):
        raise RugadValidationError("'identity' must be a mapping")
    for key in ("name", "role"):
        if key not in identity:
            raise RugadValidationError(f"'identity' missing required key: '{key}'")

    rules = config.get("operating_rules")
    if not isinstance(rules, list) or not rules:
        raise RugadValidationError("'operating_rules' must be a non-empty list")


class RugadEngine:
    """Builds a concise subconscious brief for prompt injection and UI inspection."""

    def __init__(self, rugad_yaml_path: str = "data/rugad.yaml"):
        self._rugad_yaml_path = rugad_yaml_path
        self._config: dict = {}
        self._last_analysis = RugadAnalysis()

    async def initialize(self) -> None:
        import asyncio

        def _read_and_validate() -> dict:
            with open(self._rugad_yaml_path, "r", encoding="utf-8") as f:
                config = yaml.safe_load(f) or {}
            validate_rugad_config(config)
            return config

        self._config = await asyncio.to_thread(_read_and_validate)
        logger.info("RUGAD initialized from %s", self._rugad_yaml_path)

    @property
    def config(self) -> dict:
        return self._config

    @property
    def last_analysis(self) -> dict:
        return self._last_analysis.to_dict()

    def _keyword_hits(self, text: str, section: str) -> list[str]:
        keywords = self._config.get("keywords", {}).get(section, [])
        hits = [kw for kw in keywords if kw and kw in text]
        return hits[:3]

    @staticmethod
    def _dedupe_keep_order(values: list[str]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for value in values:
            cleaned = str(value or "").strip()
            if not cleaned or cleaned in seen:
                continue
            seen.add(cleaned)
            result.append(cleaned)
        return result

    @staticmethod
    def _similarity(a: str, b: str) -> float:
        return SequenceMatcher(None, a.strip().lower(), b.strip().lower()).ratio()

    def analyze_request(
        self,
        user_message: str,
        *,
        memory_context: str = "",
        recent_messages: list[str] | None = None,
    ) -> RugadAnalysis:
        """Analyze one request and produce a compact internal brief."""
        text = str(user_message or "").strip().lower()
        recent_messages = recent_messages or []
        if not text:
            analysis = RugadAnalysis(
                mode="calm",
                signals=[],
                suggestions=[],
                timestamp=datetime.now(timezone.utc).isoformat(),
            )
            self._last_analysis = analysis
            return analysis

        signals: list[RugadSignal] = []
        suggestions: list[str] = []

        destructive_hits = self._keyword_hits(text, "destructive")
        action_hits = self._keyword_hits(text, "actions")
        ambiguous_hits = self._keyword_hits(text, "ambiguous")
        verification_hits = self._keyword_hits(text, "verification")
        automation_hits = self._keyword_hits(text, "automation")
        creativity_hits = self._keyword_hits(text, "creativity")

        similar_recent = 0
        for previous in recent_messages[-6:]:
            if previous and self._similarity(text, previous) >= 0.72:
                similar_recent += 1

        if destructive_hits:
            signals.append(
                RugadSignal(
                    kind="safety",
                    severity="high",
                    message="The request may change files, system state, or other irreversible resources.",
                    evidence=destructive_hits,
                )
            )
            suggestions.extend(
                self._config.get("suggestion_templates", {}).get("safety", [])
            )

        if action_hits and ambiguous_hits:
            signals.append(
                RugadSignal(
                    kind="clarify",
                    severity="medium",
                    message="The request is action-oriented but the target or constraints may be underspecified.",
                    evidence=ambiguous_hits,
                )
            )
            suggestions.extend(
                self._config.get("suggestion_templates", {}).get("clarify", [])
            )

        if verification_hits:
            signals.append(
                RugadSignal(
                    kind="verification",
                    severity="medium",
                    message="This request likely benefits from direct inspection, fresh data, or tool-backed verification.",
                    evidence=verification_hits,
                )
            )
            suggestions.extend(
                self._config.get("suggestion_templates", {}).get("verification", [])
            )

        if automation_hits or similar_recent >= 2:
            evidence = automation_hits or ["repeated-request-pattern"]
            signals.append(
                RugadSignal(
                    kind="automation",
                    severity="medium" if similar_recent >= 2 else "low",
                    message="This looks repetitive or process-like and may deserve a macro, reminder, or pipeline.",
                    evidence=evidence,
                )
            )
            suggestions.extend(
                self._config.get("suggestion_templates", {}).get("automation", [])
            )

        if creativity_hits:
            signals.append(
                RugadSignal(
                    kind="ideation",
                    severity="low",
                    message="The user is inviting exploration, so multiple angles or novel options may outperform a single default path.",
                    evidence=creativity_hits,
                )
            )
            suggestions.extend(
                self._config.get("suggestion_templates", {}).get("ideation", [])
            )

        if memory_context and ("habit" in memory_context.lower() or "macro" in memory_context.lower()):
            suggestions.append(
                "Check whether an existing macro, habit, or saved workflow can solve this faster."
            )

        suggestions = self._dedupe_keep_order(suggestions)[:4]
        high_risk = any(signal.severity == "high" for signal in signals)
        mode = "guarded" if high_risk else ("watchful" if signals else "calm")

        analysis = RugadAnalysis(
            mode=mode,
            signals=signals[:4],
            suggestions=suggestions,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
        self._last_analysis = analysis
        return analysis

    def render_rugad_block(
        self,
        user_message: str = "",
        *,
        memory_context: str = "",
        recent_messages: list[str] | None = None,
    ) -> str:
        """Render RUGAD block for system prompt injection."""
        analysis = self.analyze_request(
            user_message,
            memory_context=memory_context,
            recent_messages=recent_messages,
        )

        identity = self._config.get("identity", {})
        rules = self._config.get("operating_rules", [])

        lines = [
            "<rugad>",
            f"Identity: {identity.get('name', 'RUGAD')} - {identity.get('role', '')}",
            f"Mission: {str(self._config.get('mission', '')).strip()}",
            f"Mode: {analysis.mode}",
        ]

        if rules:
            lines.append("Operating rules:")
            for rule in rules[:4]:
                lines.append(f"- {rule}")

        if analysis.signals:
            lines.append("Current signals:")
            for signal in analysis.signals:
                evidence = f" ({', '.join(signal.evidence)})" if signal.evidence else ""
                lines.append(
                    f"- {signal.kind}/{signal.severity}: {signal.message}{evidence}"
                )

        if analysis.suggestions:
            lines.append("Current suggestions:")
            for suggestion in analysis.suggestions:
                lines.append(f"- {suggestion}")

        lines.append("</rugad>")
        return "\n".join(lines)

    def get_public_state(self) -> dict:
        """Expose config + last analysis for the web UI."""
        return {
            "config": self._config,
            "last_analysis": self._last_analysis.to_dict(),
        }
