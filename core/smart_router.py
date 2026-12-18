"""
Smart Router — hybrid task classifier for auto-mode backend selection.

Analyzes user messages and routes to the optimal backend:
CLI backends (Claude Code, Codex, Cursor) for coding/file tasks,
provider_api for questions, analysis, web, and vision tasks.

Classification: heuristic-first, with optional LLM fallback for ambiguous cases.
"""

import json
import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import shutil
import time

from providers.base import Message, TaskType

logger = logging.getLogger(__name__)

# Cache shutil.which() results — CLI binaries don't change during runtime
_which_cache: dict[str, tuple[bool, float]] = {}
_WHICH_TTL = 60.0  # seconds


def _cached_which(binary: str) -> bool:
    """Check if binary exists on PATH with 60s TTL cache."""
    now = time.monotonic()
    cached = _which_cache.get(binary)
    if cached and (now - cached[1]) < _WHICH_TTL:
        return cached[0]
    result = shutil.which(binary) is not None
    _which_cache[binary] = (result, now)
    return result


# ── Enums ────────────────────────────────────────────────────────────────


class TaskCategory(Enum):
    CODE_EDIT = "code_edit"  # Modify existing code/files
    CODE_GEN = "code_gen"  # Generate new code from scratch
    FILE_OPS = "file_ops"  # File system operations
    SHELL_CMD = "shell_cmd"  # Run shell/terminal commands
    QUESTION = "question"  # General Q&A, conversational
    ANALYSIS = "analysis"  # Code review, debugging, explanation
    WEB = "web"  # Web search, URL fetching
    VISION = "vision"  # Image analysis (multimodal)
    SYSTEM_CTRL = "system_ctrl"  # PC control, notes, reminders


class Backend(Enum):
    CLAUDE_CLI = "claude_code_cli"
    CODEX_CLI = "codex_cli"
    COPILOT_CLI = "copilot_cli"
    CURSOR_CLI = "cursor_cli"
    PROVIDER_API = "provider_api"


# ── Data structures ──────────────────────────────────────────────────────


@dataclass
class RouterDecision:
    backend: Backend
    category: TaskCategory
    confidence: float  # 0.0 - 1.0
    reasoning: str
    used_llm: bool = False
    fallback_chain: list[Backend] = field(default_factory=list)


# ── Heuristic patterns ──────────────────────────────────────────────────

# Code editing patterns (modify existing code/files)
_CODE_EDIT_PATTERNS = [
    re.compile(
        r"\b(edit|refactor|modify|change|update|patch|fix)\b.*\b(file|code|function|class|module|method|component)\b",
        re.I,
    ),
    re.compile(
        r"\b(отредактируй|измени|поправь|пофикси|обнови|исправь|рефактор)\b.*\b(файл|код|функци|класс|модуль|метод|компонент)\b",
        re.I,
    ),
    re.compile(
        r"\b(fix|patch|hotfix|bugfix)\b.*\b(bug|issue|error|crash|problem)\b", re.I
    ),
    re.compile(
        r"\b(добавь|убери|удали|замени)\b.*\b(в файл|в код|из файл|из код)\b", re.I
    ),
]

# Code generation patterns (create new code)
_CODE_GEN_PATTERNS = [
    re.compile(
        r"\b(create|implement|build|generate|write|develop)\b.*\b(function|class|script|module|api|endpoint|component|app|service)\b",
        re.I,
    ),
    re.compile(
        r"\b(напиши|реализуй|создай|разработай|сделай|сгенерируй)\b.*\b(функци|класс|скрипт|модуль|api|endpoint|компонент|приложени|сервис|бот)\b",
        re.I,
    ),
    re.compile(r"^(напиши|write|implement|create)\s", re.I),
]

# Shell command patterns
_SHELL_PATTERNS = [
    re.compile(r"^(run|execute|запусти|выполни)\s", re.I),
    re.compile(
        r"\b(pip|npm|yarn|pnpm|git|docker|make|cargo|go\s+run|python\s+-m)\b", re.I
    ),
    re.compile(r"\b(shell|terminal|cmd|bash|powershell|команд[уы]?)\b", re.I),
    re.compile(r"\b(install|uninstall|upgrade|установи|удали пакет)\b", re.I),
]

# File operations patterns
_FILE_OPS_PATTERNS = [
    re.compile(
        r"\b(create|delete|rename|move|copy|mkdir)\b.*\b(file|folder|directory|dir)\b",
        re.I,
    ),
    re.compile(
        r"\b(создай|удали|переименуй|перемести|скопируй)\b.*\b(файл|папк|директори|каталог)\b",
        re.I,
    ),
]

# Code analysis patterns
_ANALYSIS_PATTERNS = [
    re.compile(
        r"\b(review|audit|analyze|debug|explain|inspect|trace)\b.*\b(code|function|class|module|file|error|bug|logic)\b",
        re.I,
    ),
    re.compile(
        r"\b(ревью|проанализируй|разбери|отладь|объясни|проверь)\b.*\b(код|функци|класс|модуль|файл|ошибк|баг|логик)\b",
        re.I,
    ),
    re.compile(
        r"\b(what's wrong|что не так|find.*(bug|issue)|найди.*(баг|ошибк))\b", re.I
    ),
]

# Web/search patterns
_WEB_PATTERNS = [
    re.compile(r"\b(search|google|browse|fetch url|look up|find online)\b", re.I),
    re.compile(r"\b(погугли|найди в интернете|поищи|загугли)\b", re.I),
    re.compile(r"https?://\S+", re.I),
]

# System control / simple action patterns
_SYSTEM_CTRL_PATTERNS = [
    re.compile(
        r"\b(погода|weather|курс|exchange|новости|news|громкость|volume|screenshot|скриншот)\b",
        re.I,
    ),
    re.compile(
        r"\b(напомни|reminder|заметк|note|список задач|todo|будильник|alarm|таймер|timer)\b",
        re.I,
    ),
    re.compile(
        r"\b(открой|закрой|запусти|включи|выключи)\b.*\b(приложени|программ|app)\b",
        re.I,
    ),
]

# File path detection (strong signal for CLI)
_FILE_PATH_RE = re.compile(
    r"(?:^|\s)(?:[A-Za-z]:[\\/]|\./|\.\./)?\S+\.(py|js|ts|tsx|jsx|css|html|yaml|yml|json|md|txt|toml|cfg|sh|bat|sql|go|rs|java|cpp|c|h)\b",
    re.I,
)

# Code-adjacent keywords (boost CLI confidence when combined with other signals)
_CODE_KEYWORDS = re.compile(
    r"\b(код|code|функци|function|класс|class|модуль|module|метод|method|api|endpoint|frontend|backend|database|sql|query|компонент|component)\b",
    re.I,
)


# ── LLM classification prompt ───────────────────────────────────────────

_CLASSIFY_SYSTEM = (
    "You are a task classifier. Given a user message, respond with ONLY a JSON object (no markdown):\n"
    '{"category":"<code_edit|code_gen|file_ops|shell_cmd|question|analysis|web|vision|system_ctrl>","needs_cli":<true|false>,"confidence":<0.0-1.0>}\n\n'
    "Rules:\n"
    "- needs_cli=true if the task requires reading/writing files, running commands, or modifying code on disk\n"
    "- needs_cli=false for conversational questions, web search, notes/reminders, or system control\n"
    "- code_edit: modify existing code. code_gen: create new code. analysis: review/debug/explain code\n"
    "- file_ops: create/delete/move files. shell_cmd: terminal commands. web: internet search/fetch\n"
    "- question: general Q&A. system_ctrl: PC control, notes, reminders. vision: image analysis"
)


# ── SmartRouter class ────────────────────────────────────────────────────


_BACKEND_MAP = {
    "claude": Backend.CLAUDE_CLI,
    "codex": Backend.CODEX_CLI,
    "copilot": Backend.COPILOT_CLI,
    "cursor": Backend.CURSOR_CLI,
}


class SmartRouter:
    """Hybrid task classifier + backend router for Auto mode.

    Classifies user messages via heuristics (fast) with optional LLM fallback
    for ambiguous cases. Routes to CLI backends or provider_api based on task type.
    """

    def __init__(
        self,
        router: Any,  # ProviderRouter — for LLM classification calls
        llm_gateway: Any | None = None,
        bridges: dict[str, Any] | None = None,
        confidence_threshold: float = 0.7,
        llm_enabled: bool = True,
        cli_priority: list[Backend] | None = None,
    ):
        self._router = router
        self._llm_gateway = llm_gateway
        self._bridges = bridges or {}
        self._confidence_threshold = confidence_threshold
        self._llm_enabled = llm_enabled
        self._cli_priority = cli_priority or [
            Backend.CLAUDE_CLI,
            Backend.CODEX_CLI,
            Backend.CURSOR_CLI,
        ]

    # ── Public API ───────────────────────────────────────────────────

    async def route(self, text: str | list) -> RouterDecision:
        """Full routing pipeline: classify → optional LLM → availability check → fallback."""

        # 1. Multimodal → provider_api immediately (CLIs don't handle images)
        if isinstance(text, list):
            return RouterDecision(
                backend=Backend.PROVIDER_API,
                category=TaskCategory.VISION,
                confidence=1.0,
                reasoning="Vision/multimodal → API",
            )

        # 2. Heuristic classification
        decision = self.classify_heuristic(text)

        # 3. LLM fallback for low-confidence cases
        if decision.confidence < self._confidence_threshold and self._llm_enabled:
            try:
                llm_decision = await self._classify_llm(text)
                if llm_decision and llm_decision.confidence > decision.confidence:
                    decision = llm_decision
                    decision.used_llm = True
            except Exception as e:
                logger.warning("SmartRouter LLM classification failed: %s", e)

        # 4. Build fallback chain
        if decision.backend != Backend.PROVIDER_API:
            chain = [b for b in self._cli_priority if b != decision.backend]
            chain.append(Backend.PROVIDER_API)
            decision.fallback_chain = chain
        else:
            decision.fallback_chain = []

        # 5. Availability check + fallback
        if not self._check_availability(decision.backend):
            original = decision.backend
            resolved = False
            for fallback in decision.fallback_chain:
                if self._check_availability(fallback):
                    decision.reasoning += (
                        f" [{original.value} unavail → {fallback.value}]"
                    )
                    decision.backend = fallback
                    resolved = True
                    break
            if not resolved:
                decision.backend = Backend.PROVIDER_API
                decision.reasoning += " [all CLI unavail → API]"

        return decision

    def classify_heuristic(self, text: str) -> RouterDecision:
        """Keyword/regex classification. Returns decision with confidence score."""
        t = text.strip()
        t_lower = t.lower()

        # --- High confidence: specific patterns ---

        # Shell commands
        for pat in _SHELL_PATTERNS:
            if pat.search(t):
                return RouterDecision(
                    backend=Backend.CLAUDE_CLI,
                    category=TaskCategory.SHELL_CMD,
                    confidence=0.9,
                    reasoning="Shell/command execution → CLI",
                )

        # File operations
        for pat in _FILE_OPS_PATTERNS:
            if pat.search(t):
                return RouterDecision(
                    backend=Backend.CLAUDE_CLI,
                    category=TaskCategory.FILE_OPS,
                    confidence=0.85,
                    reasoning="File operations → CLI",
                )

        # Code editing
        for pat in _CODE_EDIT_PATTERNS:
            if pat.search(t):
                return RouterDecision(
                    backend=Backend.CLAUDE_CLI,
                    category=TaskCategory.CODE_EDIT,
                    confidence=0.9,
                    reasoning="Code editing → CLI",
                )

        # Code generation
        for pat in _CODE_GEN_PATTERNS:
            if pat.search(t):
                return RouterDecision(
                    backend=Backend.CLAUDE_CLI,
                    category=TaskCategory.CODE_GEN,
                    confidence=0.9,
                    reasoning="Code generation → CLI",
                )

        # Code analysis
        for pat in _ANALYSIS_PATTERNS:
            if pat.search(t):
                return RouterDecision(
                    backend=Backend.CLAUDE_CLI,
                    category=TaskCategory.ANALYSIS,
                    confidence=0.85,
                    reasoning="Code analysis → CLI",
                )

        # Web search
        for pat in _WEB_PATTERNS:
            if pat.search(t):
                return RouterDecision(
                    backend=Backend.PROVIDER_API,
                    category=TaskCategory.WEB,
                    confidence=0.9,
                    reasoning="Web search → API",
                )

        # System control / simple actions
        for pat in _SYSTEM_CTRL_PATTERNS:
            if pat.search(t):
                return RouterDecision(
                    backend=Backend.PROVIDER_API,
                    category=TaskCategory.SYSTEM_CTRL,
                    confidence=0.9,
                    reasoning="System action → API",
                )

        # --- Medium confidence: contextual signals ---

        # File paths in text → likely CLI task
        if _FILE_PATH_RE.search(t):
            return RouterDecision(
                backend=Backend.CLAUDE_CLI,
                category=TaskCategory.CODE_EDIT,
                confidence=0.85,
                reasoning="File paths detected → CLI",
            )

        # Short message without code keywords → likely simple question
        if len(t) < 40 and not _CODE_KEYWORDS.search(t):
            return RouterDecision(
                backend=Backend.PROVIDER_API,
                category=TaskCategory.QUESTION,
                confidence=0.8,
                reasoning="Short question → API",
            )

        # Has code keywords but no strong pattern match
        if _CODE_KEYWORDS.search(t):
            return RouterDecision(
                backend=Backend.CLAUDE_CLI,
                category=TaskCategory.CODE_GEN,
                confidence=0.6,
                reasoning="Code keywords → CLI (low conf)",
            )

        # --- Low confidence: fallback ---
        return RouterDecision(
            backend=Backend.PROVIDER_API,
            category=TaskCategory.QUESTION,
            confidence=0.5,
            reasoning="No strong signals → API (low conf)",
        )

    # ── Private methods ──────────────────────────────────────────────

    async def _classify_llm(self, text: str) -> RouterDecision | None:
        """Lightweight LLM call for ambiguous messages."""
        if self._llm_gateway is None:
            return None
        route = self._router.select_provider(TaskType.CHAT, prefer_light=True)
        if not route:
            return None
        provider, model = route

        prompt = f"User message: {text[:500]}"
        messages = [
            Message(role="system", content=_CLASSIFY_SYSTEM),
            Message(role="user", content=prompt),
        ]

        import asyncio

        try:
            result_tuple = await asyncio.wait_for(
                self._llm_gateway.complete(
                    messages,
                    TaskType.CHAT,
                    provider=provider,
                    model=model,
                    prefer_light=True,
                    purpose="smart_router_classify",
                ),
                timeout=5.0,
            )
            result = result_tuple[0]
        except asyncio.TimeoutError:
            logger.warning("SmartRouter LLM classify timed out")
            return None
        if result is None:
            return None

        raw = result.content.strip()
        # Strip markdown fences if present
        if raw.startswith("```"):
            raw = re.sub(r"^```\w*\n?", "", raw)
            raw = re.sub(r"\n?```$", "", raw)

        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            logger.warning("SmartRouter LLM returned invalid JSON: %s", raw[:200])
            return None

        category_str = data.get("category", "question")
        needs_cli = data.get("needs_cli", False)
        confidence = min(1.0, max(0.0, float(data.get("confidence", 0.5))))

        try:
            category = TaskCategory(category_str)
        except ValueError:
            category = TaskCategory.QUESTION

        backend = self._cli_priority[0] if needs_cli else Backend.PROVIDER_API

        return RouterDecision(
            backend=backend,
            category=category,
            confidence=confidence,
            reasoning=f"LLM: {category_str}, cli={needs_cli}",
            used_llm=True,
        )

    def _check_availability(self, backend: Backend) -> bool:
        """Check if a backend is available for use."""
        if backend == Backend.PROVIDER_API:
            return True  # Always available as ultimate fallback

        bridge_map = {
            Backend.CLAUDE_CLI: "claude",
            Backend.CODEX_CLI: "codex",
            Backend.COPILOT_CLI: "copilot",
            Backend.CURSOR_CLI: "cursor",
        }
        key = bridge_map.get(backend)
        if not key:
            return False

        bridge = self._bridges.get(key)
        if bridge is None:
            # Bridge not yet created — check if CLI binary exists (cached)
            cli_binaries = {
                "claude": "claude",
                "codex": "codex",
                "copilot": "copilot",
                "cursor": "agent",
            }
            return _cached_which(cli_binaries.get(key, ""))

        return getattr(bridge, "is_available", False)

    # ── Settings update ──────────────────────────────────────────────

    def update_settings(
        self,
        confidence_threshold: float | None = None,
        llm_enabled: bool | None = None,
        cli_priority_str: str | None = None,
    ) -> None:
        """Update router settings at runtime."""
        if confidence_threshold is not None:
            self._confidence_threshold = max(0.0, min(1.0, confidence_threshold))
        if llm_enabled is not None:
            self._llm_enabled = llm_enabled
        if cli_priority_str is not None:
            parsed = []
            for name in cli_priority_str.split(","):
                name = name.strip()
                if name in _BACKEND_MAP:
                    parsed.append(_BACKEND_MAP[name])
            if parsed:
                self._cli_priority = parsed

    def get_settings(self) -> dict:
        """Return current settings as dict."""
        priority_names = {v: k for k, v in _BACKEND_MAP.items()}
        return {
            "confidence_threshold": self._confidence_threshold,
            "llm_enabled": self._llm_enabled,
            "cli_priority": ",".join(
                priority_names.get(b, b.value) for b in self._cli_priority
            ),
        }
