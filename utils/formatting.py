"""Markdown to Telegram HTML converter.

Uses only stdlib (re). Handles Telegram's supported HTML subset:
<b>, <i>, <s>, <code>, <pre>, <a href="">.
"""

import re

# Placeholder prefix unlikely to appear in real text
_PH = "\x00CB\x00"


def md_to_telegram_html(text: str) -> str:
    """Convert markdown text to Telegram-compatible HTML.

    Processing order:
    1. Extract and protect fenced code blocks (replace with placeholders)
    2. Extract and protect inline code (replace with placeholders)
    3. Escape HTML special chars in remaining text
    4. Apply markdown -> HTML transformations
    5. Strip stray markdown characters
    6. Restore inline code and code blocks
    """
    if not text or not text.strip():
        return text or ""

    # -- Phase 1: Extract fenced code blocks --
    code_blocks: list[str] = []

    def _save_code_block(m: re.Match) -> str:
        lang = m.group(1) or ""
        code = m.group(2)
        # Escape HTML inside code blocks
        code = _escape_html(code)
        if lang:
            html = f"<pre><code class=\"language-{_escape_html(lang)}\">{code}</code></pre>"
        else:
            html = f"<pre><code>{code}</code></pre>"
        idx = len(code_blocks)
        code_blocks.append(html)
        return f"{_PH}CODEBLOCK{idx}{_PH}"

    text = re.sub(
        r"```(\w*)\n(.*?)```",
        _save_code_block,
        text,
        flags=re.DOTALL,
    )

    # -- Phase 2: Extract inline code --
    inline_codes: list[str] = []

    def _save_inline_code(m: re.Match) -> str:
        code = _escape_html(m.group(1))
        html = f"<code>{code}</code>"
        idx = len(inline_codes)
        inline_codes.append(html)
        return f"{_PH}INLINE{idx}{_PH}"

    text = re.sub(r"`([^`]+)`", _save_inline_code, text)

    # -- Phase 3: Escape HTML in remaining text --
    text = _escape_html(text)

    # -- Phase 4: Markdown transformations --

    # Links: [text](url)
    text = re.sub(
        r"\[([^\]]+)\]\(([^)]+)\)",
        r'<a href="\2">\1</a>',
        text,
    )

    # Headers: # text -> <b>text</b>
    text = re.sub(
        r"^#{1,6}\s+(.+)$",
        r"<b>\1</b>",
        text,
        flags=re.MULTILINE,
    )

    # Bold: **text**
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)

    # Bold with underscores: __text__
    text = re.sub(r"__(.+?)__", r"<b>\1</b>", text)

    # Italic: *text* вЂ” content must start/end with non-space to avoid matching stray *
    text = re.sub(r"(?<!\w)\*(\S(?:[^*]*\S)?)\*(?!\w)", r"<i>\1</i>", text)

    # Italic with underscores: _text_
    text = re.sub(r"(?<!\w)_(\S(?:[^_]*\S)?)_(?!\w)", r"<i>\1</i>", text)

    # Strikethrough: ~~text~~
    text = re.sub(r"~~(.+?)~~", r"<s>\1</s>", text)

    # Bullet lists: - item or * item -> bullet
    text = re.sub(
        r"^[\-\*]\s+(.+)$",
        "\u2022 \\1",
        text,
        flags=re.MULTILINE,
    )

    # Numbered lists: keep as-is (already fine for Telegram)

    # -- Phase 5: Strip stray markdown characters --
    # Remove isolated *, _, ~ that weren't part of valid patterns
    # Be careful not to strip inside restored placeholders
    text = re.sub(r"(?<![a-zA-Z0-9])[\*_~](?![a-zA-Z0-9])", "", text)

    # -- Phase 6: Restore placeholders --
    # Restore inline code
    for idx, html in enumerate(inline_codes):
        text = text.replace(f"{_PH}INLINE{idx}{_PH}", html)

    # Restore code blocks
    for idx, html in enumerate(code_blocks):
        text = text.replace(f"{_PH}CODEBLOCK{idx}{_PH}", html)

    return text.strip()


def _escape_html(text: str) -> str:
    """Escape HTML special characters."""
    text = text.replace("&", "&amp;")
    text = text.replace("<", "&lt;")
    text = text.replace(">", "&gt;")
    return text

