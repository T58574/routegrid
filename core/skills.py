import re
import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable

from tools.registry import ToolRegistry

logger = logging.getLogger(__name__)

_CURRENCY_MAP: dict[str, str] = {
    "доллар": "USD", "dollar": "USD", "usd": "USD",
    "евро": "EUR", "euro": "EUR", "eur": "EUR",
    "рубл": "RUB", "рубль": "RUB", "rub": "RUB", "ruble": "RUB",
    "биткоин": "BTC", "bitcoin": "BTC", "btc": "BTC",
    "фунт": "GBP", "pound": "GBP", "gbp": "GBP",
    "юань": "CNY", "yuan": "CNY", "cny": "CNY",
    "йен": "JPY", "yen": "JPY", "jpy": "JPY",
    "тенге": "KZT", "kzt": "KZT",
    "гривн": "UAH", "uah": "UAH",
    "злот": "PLN", "pln": "PLN",
    "лир": "TRY", "try": "TRY",
    "эфир": "ETH", "ethereum": "ETH", "eth": "ETH",
}

_COMPOUND_SEP = re.compile(r"\s+(?:и|а также)\s+")


def _map_currency(text: str) -> str:
    t = text.lower().strip()
    for key, code in _CURRENCY_MAP.items():
        if t.startswith(key):
            return code
    return t.upper()


def _parse_remind_at(m: re.Match) -> dict:
    text = m.group("text").strip()
    amount = int(m.group("amount"))
    unit = m.group("unit").lower()
    if unit.startswith("мин"):
        delta = timedelta(minutes=amount)
    elif unit.startswith("час"):
        delta = timedelta(hours=amount)
    elif unit.startswith("сек"):
        delta = timedelta(seconds=amount)
    elif unit.startswith("день") or unit.startswith("дн"):
        delta = timedelta(days=amount)
    else:
        delta = timedelta(minutes=amount)
    remind_at = (datetime.now() + delta).isoformat(timespec="seconds")
    return {"text": text, "remind_at": remind_at}


@dataclass
class SkillDefinition:
    name: str
    tool_name: str
    patterns: list[re.Pattern]
    arg_extractor: Callable[[re.Match], dict]
    keywords: list[str]


@dataclass
class SkillMatch:
    skill_name: str
    tool_name: str
    tool_args: dict
    confidence: float = 1.0
    _compound: list["SkillMatch"] = field(default_factory=list, repr=False)


class SkillRouter:
    def __init__(self, tool_registry: ToolRegistry):
        self._tool_registry = tool_registry
        self._last_skill: str | None = None
        self._last_args: dict = {}
        self._skills: list[SkillDefinition] = []
        self._register_builtin_skills()

    def _register_builtin_skills(self) -> None:
        self._skills = [
            SkillDefinition(
                name="weather",
                tool_name="get_weather",
                patterns=[
                    re.compile(r"погод[уа]?\s+(?:в\s+)?(?P<city>\w+)", re.I),
                    re.compile(r"weather\s+(?:in\s+)?(?P<city>\w+)", re.I),
                    re.compile(r"какая\s+погода\s+(?:в\s+)?(?P<city>\w+)", re.I),
                ],
                arg_extractor=lambda m: {"city": m.group("city")},
                keywords=["погод", "weather"],
            ),
            SkillDefinition(
                name="currency",
                tool_name="get_exchange_rate",
                patterns=[
                    re.compile(
                        r"^(?P<amount>[\d.,]+)\s+(?P<from>\w+)\s+(?:в|to)\s+(?P<to>\w+)", re.I
                    ),
                    re.compile(r"^курс\s+(?P<from>\w+)(?:\s+к\s+(?P<to>\w+))?$", re.I),
                    re.compile(r"^(?P<from>\w+)\s+к\s+(?P<to>\w+)$", re.I),
                ],
                arg_extractor=lambda m: {
                    "from_currency": _map_currency(m.group("from")),
                    "to_currency": _map_currency(m.group("to")) if _safe_group(m, "to") else "RUB",
                    "amount": float((m.group("amount") if _safe_group(m, "amount") else "1").replace(",", ".")),
                },
                keywords=["курс", "валют", "доллар", "евро", "биткоин", "рубл", "exchange", "currency"],
            ),
            SkillDefinition(
                name="news",
                tool_name="get_news",
                patterns=[
                    re.compile(r"^новости\s+(?:про|о|об\s+)?(?P<query>.+)", re.I),
                    re.compile(r"^(?P<query>.+)\s+новости$", re.I),
                    re.compile(r"^новости$", re.I),
                    re.compile(r"news(?:\s+about\s+(?P<query>.+))?", re.I),
                ],
                arg_extractor=lambda m: {"query": (_safe_group(m, "query") or "").strip()},
                keywords=["новости", "news"],
            ),
            SkillDefinition(
                name="open_app",
                tool_name="open_application",
                patterns=[
                    re.compile(r"^(?:открой|запусти|launch|open)\s+(?P<name>.+)", re.I),
                ],
                arg_extractor=lambda m: {"name": m.group("name").strip()},
                keywords=["открой", "запусти", "open", "launch"],
            ),
            SkillDefinition(
                name="close_app",
                tool_name="close_application",
                patterns=[
                    re.compile(r"^(?:закрой|close)\s+(?P<name>.+)", re.I),
                ],
                arg_extractor=lambda m: {"name": m.group("name").strip()},
                keywords=["закрой", "close"],
            ),
            SkillDefinition(
                name="screenshot",
                tool_name="take_screenshot",
                patterns=[
                    re.compile(r"(?:скриншот|screenshot|снимок\s+экрана)", re.I),
                ],
                arg_extractor=lambda m: {},
                keywords=["скриншот", "screenshot"],
            ),
            SkillDefinition(
                name="system_info",
                tool_name="get_system_info",
                patterns=[
                    re.compile(r"(?:статус|система|cpu|ram|память|процессор|system\s+info|sysinfo)", re.I),
                ],
                arg_extractor=lambda m: {},
                keywords=["статус", "система", "cpu", "ram", "память", "процессор"],
            ),
            SkillDefinition(
                name="volume_control",
                tool_name="media_control",
                patterns=[
                    re.compile(r"(?:тише|volume\s+down)", re.I),
                    re.compile(r"(?:громче|volume\s+up)", re.I),
                ],
                arg_extractor=lambda m: {
                    "action": "volume_down" if re.search(r"тише|down", m.group(0), re.I) else "volume_up"
                },
                keywords=["тише", "громче"],
            ),
            SkillDefinition(
                name="volume_set",
                tool_name="set_volume",
                patterns=[
                    re.compile(r"(?:громкость|volume)\s+(?:на\s+)?(?P<percent>\d+)", re.I),
                ],
                arg_extractor=lambda m: {"percent": int(m.group("percent"))},
                keywords=["громкость", "volume"],
            ),
            SkillDefinition(
                name="mute",
                tool_name="set_mute",
                patterns=[
                    re.compile(r"(?:mute|без\s+звука|заглуши)", re.I),
                    re.compile(r"(?:unmute|включи\s+звук)", re.I),
                ],
                arg_extractor=lambda m: {
                    "muted": not bool(re.search(r"unmute|включи\s+звук", m.group(0), re.I))
                },
                keywords=["mute", "без звука", "заглуши", "unmute"],
            ),
            SkillDefinition(
                name="media",
                tool_name="media_control",
                patterns=[
                    re.compile(r"(?P<action>пауза|pause|play|воспроизвед|следующий|next|предыдущий|previous|стоп|stop)", re.I),
                ],
                arg_extractor=lambda m: {"action": _map_media_action(m.group("action"))},
                keywords=["пауза", "pause", "play", "следующий", "next", "предыдущий", "previous", "стоп"],
            ),
            SkillDefinition(
                name="web_search",
                tool_name="web_search",
                patterns=[
                    re.compile(r"^(?:найди|поищи|search|find|загугли)\s+(?P<query>.+)", re.I),
                ],
                arg_extractor=lambda m: {"query": m.group("query").strip()},
                keywords=["найди", "поищи", "загугли", "search", "find"],
            ),
            SkillDefinition(
                name="create_note",
                tool_name="create_note",
                patterns=[
                    re.compile(r"^(?:запиши|заметка|note down|write down)[:\s]+(?P<title>.+)", re.I),
                    re.compile(r"^создай\s+заметку\s+(?P<title>.+)", re.I),
                ],
                arg_extractor=lambda m: {"title": m.group("title").strip()},
                keywords=["запиши", "заметка", "заметку", "note"],
            ),
            SkillDefinition(
                name="list_notes",
                tool_name="list_notes",
                patterns=[
                    re.compile(r"(?:список\s+заметок|мои\s+заметки|list\s+notes|show\s+notes)", re.I),
                ],
                arg_extractor=lambda m: {},
                keywords=["список заметок", "мои заметки", "list notes"],
            ),
            SkillDefinition(
                name="reminder",
                tool_name="create_reminder",
                patterns=[
                    re.compile(
                        r"напомни\s+(?P<text>.+?)\s+через\s+(?P<amount>\d+)\s+(?P<unit>минут|минуту|час|часа|часов|секунд|секунду|день|дней|дня)",
                        re.I,
                    ),
                    re.compile(
                        r"remind\s+(?:me\s+)?(?P<text>.+?)\s+in\s+(?P<amount>\d+)\s+(?P<unit>minutes?|hours?|seconds?|days?)",
                        re.I,
                    ),
                ],
                arg_extractor=_parse_remind_at,
                keywords=["напомни", "remind"],
            ),
            SkillDefinition(
                name="list_reminders",
                tool_name="list_reminders",
                patterns=[
                    re.compile(r"(?:список\s+напоминаний|мои\s+напоминания|list\s+reminders)", re.I),
                ],
                arg_extractor=lambda m: {},
                keywords=["список напоминаний", "мои напоминания", "list reminders"],
            ),
        ]

    def _match_skill(self, text: str) -> SkillMatch | None:
        t = text.lower().strip()
        for skill in self._skills:
            if not any(kw in t for kw in skill.keywords):
                continue
            for pattern in skill.patterns:
                m = pattern.search(text)
                if m:
                    try:
                        args = skill.arg_extractor(m)
                        return SkillMatch(skill.name, skill.tool_name, args)
                    except Exception:
                        logger.debug(f"arg_extractor failed for {skill.name}", exc_info=True)
        return None

    def _try_followup(self, text: str) -> SkillMatch | None:
        if not self._last_skill or len(text) > 50:
            return None
        t = text.lower().strip()
        # "а в {city}?" → update weather city
        m = re.match(r"^а\s+(?:в\s+)?(?P<city>[a-zа-яёA-ZА-ЯЁ]+)\??$", t)
        if m and self._last_skill == "weather":
            args = {**self._last_args, "city": m.group("city").capitalize()}
            return SkillMatch("weather", "get_weather", args)
        # "а {currency}?" → update from_currency
        m = re.match(r"^а\s+(?P<cur>[a-zа-яёA-ZА-ЯЁ]+)\??$", t)
        if m and self._last_skill == "currency":
            new_from = _map_currency(m.group("cur"))
            to = self._last_args.get("to_currency", "RUB")
            # Avoid same→same (e.g. prior was USD→EUR, follow-up "а евро?" → EUR→RUB)
            if new_from == to:
                to = "RUB" if new_from != "RUB" else "USD"
            args = {**self._last_args, "from_currency": new_from, "to_currency": to}
            return SkillMatch("currency", "get_exchange_rate", args)
        return None

    def try_match(self, text: str) -> SkillMatch | None:
        # Long messages → let LLM decide, don't try skill shortcuts
        words = text.strip().split()
        if len(words) > 12 or len(text) > 120:
            return None

        parts = _COMPOUND_SEP.split(text.strip())
        if len(parts) > 1:
            matches = [self._match_skill(p.strip()) for p in parts]
            valid = [m for m in matches if m is not None]
            if len(valid) > 1:
                primary = valid[0]
                primary._compound = valid[1:]
                return primary
            if len(valid) == 1:
                return valid[0]

        result = self._match_skill(text)
        if result:
            return result
        return self._try_followup(text)

    async def execute(self, match: SkillMatch) -> str:
        all_matches = [match] + match._compound
        if len(all_matches) > 1:
            tasks = [self._tool_registry.execute(m.tool_name, m.tool_args) for m in all_matches]
            results = await asyncio.gather(*tasks)
            self._last_skill = match.skill_name
            self._last_args = match.tool_args
            return "\n\n---\n\n".join(results)

        result = await self._tool_registry.execute(match.tool_name, match.tool_args)
        self._last_skill = match.skill_name
        self._last_args = match.tool_args
        logger.info(f"Skill shortcut: {match.skill_name} → {match.tool_name}({match.tool_args})")
        return result


# --- helpers ---

def _safe_group(m: re.Match, name: str) -> str | None:
    try:
        return m.group(name)
    except IndexError:
        return None


_MEDIA_ACTION_MAP = {
    "пауза": "pause", "воспроизвед": "play", "следующий": "next",
    "предыдущий": "previous", "стоп": "pause",
    "pause": "pause", "play": "play", "next": "next", "previous": "previous", "stop": "pause",
}


def _map_media_action(raw: str) -> str:
    r = raw.lower()
    for key, val in _MEDIA_ACTION_MAP.items():
        if r.startswith(key):
            return val
    return r
