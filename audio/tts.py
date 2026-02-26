import io
import logging
import edge_tts
from config import settings
from utils.formatting import strip_for_tts

logger = logging.getLogger(__name__)


class TextToSpeech:
    """TTS using edge-tts (unlimited free) with optional ElevenLabs fallback."""

    def __init__(self):
        self.voice_ru = settings.tts_voice_ru
        self.voice_en = settings.tts_voice_en
        self.rate = settings.tts_rate

    def _detect_language(self, text: str) -> str:
        """Simple language detection based on character sets."""
        cyrillic_count = sum(1 for c in text if "\u0400" <= c <= "\u04ff")
        return "ru" if cyrillic_count > len(text) * 0.3 else "en"

    async def synthesize(self, text: str, lang: str = "") -> bytes:
        """Convert text to speech audio bytes (MP3)."""
        text = strip_for_tts(text)

        if not text.strip():
            return b""

        if not lang:
            lang = self._detect_language(text)

        voice = self.voice_ru if lang == "ru" else self.voice_en

        try:
            communicate = edge_tts.Communicate(text, voice, rate=self.rate)
            buffer = io.BytesIO()
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    buffer.write(chunk["data"])
            audio_bytes = buffer.getvalue()
            logger.info(f"TTS synthesized {len(text)} chars -> {len(audio_bytes)} bytes ({voice})")
            return audio_bytes
        except Exception as e:
            logger.error(f"TTS failed: {e}")
            raise
