import asyncio
import logging

logger = logging.getLogger(__name__)


class Translator:
    def __init__(self):
        self._ru_en = None

    def _get_translator(self):
        if self._ru_en is None:
            from deep_translator import GoogleTranslator
            self._ru_en = GoogleTranslator(source='ru', target='en')
        return self._ru_en

    def is_russian(self, text: str) -> bool:
        if not text or len(text) < 3:
            return False
        cyrillic = sum(1 for c in text if '\u0400' <= c <= '\u04ff')
        alpha = sum(1 for c in text if c.isalpha())
        return alpha > 0 and cyrillic / alpha > 0.5

    async def to_english(self, text: str) -> tuple[str, bool]:
        if not self.is_russian(text):
            return text, False
        try:
            translator = self._get_translator()
            translated = await asyncio.to_thread(translator.translate, text)
            return translated, True
        except Exception as e:
            logger.warning(f"Translation failed: {e}")
            return text, False
