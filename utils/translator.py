import asyncio
import hashlib
import logging

logger = logging.getLogger(__name__)

# Simple in-memory cache for translations (max 256 entries)
_translation_cache: dict[str, str] = {}
_CACHE_MAX = 256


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

        # Check cache first (hash to avoid collisions on long texts)
        cache_key = hashlib.md5(text.strip().encode()).hexdigest()
        if cache_key in _translation_cache:
            return _translation_cache[cache_key], True

        try:
            translator = self._get_translator()
            translated = await asyncio.to_thread(translator.translate, text)

            # Store in cache (evict oldest if full)
            if len(_translation_cache) >= _CACHE_MAX:
                # Remove first (oldest) entry
                first_key = next(iter(_translation_cache))
                del _translation_cache[first_key]
            _translation_cache[cache_key] = translated

            return translated, True
        except Exception as e:
            logger.warning(f"Translation failed: {e}")
            return text, False
