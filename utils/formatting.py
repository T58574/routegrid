"""Markdown to Telegram HTML converter."""

import re

_PH = "\x00CB\x00"


def md_to_telegram_html(t: str) -> str:
    if not t or not t.strip():
        return t or ""

    cb: list[str] = []

    def scb(m: re.Match) -> str:
        l = m.group(1) or ""
        c = m.group(2)
        c = _escape_html(c)
        if l:
            h = f"<pre><code class=\"language-{_escape_html(l)}\">{c}</code></pre>"
        else:
            h = f"<pre><code>{c}</code></pre>"
        i = len(cb)
        cb.append(h)
        return f"{_PH}CB{i}{_PH}"

    t = re.sub(r"```(\w*)\n(.*?)```", scb, t, flags=re.DOTALL)

    ic: list[str] = []

    def sic(m: re.Match) -> str:
        c = _escape_html(m.group(1))
        h = f"<code>{c}</code>"
        i = len(ic)
        ic.append(h)
        return f"{_PH}IC{i}{_PH}"

    t = re.sub(r"`([^`]+)`", sic, t)

    t = _escape_html(t)

    t = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', t)
    t = re.sub(r"^#{1,6}\s+(.+)$", r"<b>\1</b>", t, flags=re.MULTILINE)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"__(.+?)__", r"<b>\1</b>", t)
    t = re.sub(r"(?<!\w)\*(\S(?:[^*]*\S)?)\*(?!\w)", r"<i>\1</i>", t)
    t = re.sub(r"(?<!\w)_(\S(?:[^_]*\S)?)_(?!\w)", r"<i>\1</i>", t)
    t = re.sub(r"~~(.+?)~~", r"<s>\1</s>", t)
    t = re.sub(r"^[\-\*]\s+(.+)$", "\u2022 \\1", t, flags=re.MULTILINE)
    t = re.sub(r"(?<![a-zA-Z0-9])[\*_~](?![a-zA-Z0-9])", "", t)

    for i, h in enumerate(ic):
        t = t.replace(f"{_PH}IC{i}{_PH}", h)
    for i, h in enumerate(cb):
        t = t.replace(f"{_PH}CB{i}{_PH}", h)

    return t.strip()


def _escape_html(t: str) -> str:
    t = t.replace("&", "&")
    t = t.replace("<", "<")
    t = t.replace(">", ">")
    return t

