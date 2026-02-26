"""Markdown to Telegram HTML converter and TTS text stripper.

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

    # Italic: *text* — content must start/end with non-space to avoid matching stray *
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


def strip_for_tts(text: str) -> str:
    """Strip all markdown/HTML formatting for clean TTS input.

    Returns plain text with no markup, suitable for speech synthesis.
    Optimized for natural pauses via punctuation (edge-tts has no SSML support).
    """
    if not text or not text.strip():
        return text or ""

    # Remove fenced code blocks — replace with spoken label
    text = re.sub(r"```\w*\n.*?```", " ... код пропущен ... ", text, flags=re.DOTALL)

    # Remove inline code backticks
    text = re.sub(r"`([^`]+)`", r"\1", text)

    # Remove links, keep text: [text](url) -> text
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)

    # Remove headers markers, add pause after
    text = re.sub(r"^#{1,6}\s+(.+)$", r"\1.", text, flags=re.MULTILINE)

    # Remove bold markers
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"__(.+?)__", r"\1", text)

    # Remove italic markers
    text = re.sub(r"\*(.+?)\*", r"\1", text)
    text = re.sub(r"_(.+?)_", r"\1", text)

    # Remove strikethrough
    text = re.sub(r"~~(.+?)~~", r"\1", text)

    # Convert bullet lists — add comma for natural pause
    text = re.sub(r"^[\-\*]\s+", "  ", text, flags=re.MULTILINE)

    # Convert numbered lists — keep number, add pause
    text = re.sub(r"^(\d+)\.\s+", r"\1, ", text, flags=re.MULTILINE)

    # Remove any remaining stray markdown characters
    text = re.sub(r"(?<![a-zA-Z0-9])[\*_~`#](?![a-zA-Z0-9])", "", text)

    # Remove HTML tags if any slipped through
    text = re.sub(r"<[^>]+>", "", text)

    # Convert paragraph breaks to natural pauses (double newline → period + space)
    text = re.sub(r"\n{2,}", ". ", text)

    # Single newlines → comma for slight pause
    text = re.sub(r"\n", ", ", text)

    # Clean up double punctuation from conversions
    text = re.sub(r"[.,]{2,}", ".", text)
    text = re.sub(r"\.\s*,", ".", text)
    text = re.sub(r",\s*\.", ".", text)

    # Collapse multiple spaces
    text = re.sub(r" {2,}", " ", text)

    return text.strip()


def _escape_html(text: str) -> str:
    """Escape HTML special characters."""
    text = text.replace("&", "&amp;")
    text = text.replace("<", "&lt;")
    text = text.replace(">", "&gt;")
    return text
