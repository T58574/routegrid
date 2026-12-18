import asyncio, hashlib, logging

log = logging.getLogger(__name__)

_t_cache: dict[str, str] = {}
_C_MAX = 256


class Translator:
    def __init__(self):
        self._ru_en = None

    def _get_translator(self):
        if self._ru_en is None:
            from deep_translator import GoogleTranslator
            self._ru_en = GoogleTranslator(source='ru', target='en')
        return self._ru_en

    def is_russian(self, t: str) -> bool:
        if not t or len(t) < 3:
            return False
        c = sum(1 for c in t if '\u0400' <= c <= '\u04ff')
        a = sum(1 for c in t if c.isalpha())
        return a > 0 and c / a > 0.5

    async def to_english(self, t: str) -> tuple[str, bool]:
        if not self.is_russian(t):
            return t, False

        ck = hashlib.md5(t.strip().encode()).hexdigest()
        if ck in _t_cache:
            return _t_cache[ck], True

        try:
            tr = self._get_translator()
            trd = await asyncio.to_thread(tr.translate, t)

            if len(_t_cache) >= _C_MAX:
                fk = next(iter(_t_cache))
                del _t_cache[fk]
            _t_cache[ck] = trd

            return trd, True
        except Exception as e:
            log.warning(f"Translation failed: {e}")
            return t, False
