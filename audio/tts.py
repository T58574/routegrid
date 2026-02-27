import asyncio
import io
import logging
import re
from typing import AsyncIterator
import edge_tts
from config import settings
from utils.formatting import strip_for_tts

logger = logging.getLogger(__name__)

ELEVENLABS_MONTHLY_LIMIT = 10000
ELEVENLABS_WARN_THRESHOLD = 8000


class TextToSpeech:
    """TTS using edge-tts (unlimited free) with optional ElevenLabs fallback."""

    def __init__(self):
        self.voice_ru = settings.tts_voice_ru
        self.voice_en = settings.tts_voice_en
        self.rate = settings.tts_rate
        self._elevenlabs_chars_used = 0

    def _detect_language(self, text: str) -> str:
        """Simple language detection based on character sets."""
        cyrillic_count = sum(1 for c in text if "\u0400" <= c <= "\u04ff")
        return "ru" if cyrillic_count > len(text) * 0.3 else "en"

    async def _synthesize_edge(self, text: str, lang: str) -> bytes:
        voice = self.voice_ru if lang == "ru" else self.voice_en
        communicate = edge_tts.Communicate(text, voice, rate=self.rate)
        buffer = io.BytesIO()
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                buffer.write(chunk["data"])
        audio_bytes = buffer.getvalue()
        logger.info(f"TTS (edge) synthesized {len(text)} chars -> {len(audio_bytes)} bytes ({voice})")
        return audio_bytes

    async def _synthesize_elevenlabs(self, text: str) -> bytes:
        from elevenlabs.client import ElevenLabs

        if self._elevenlabs_chars_used + len(text) > ELEVENLABS_MONTHLY_LIMIT:
            raise RuntimeError(
                f"ElevenLabs monthly limit reached ({self._elevenlabs_chars_used}/{ELEVENLABS_MONTHLY_LIMIT} chars)"
            )

        voice_id = settings.elevenlabs_voice_id or "JBFqnCBsd6RMkjVDRZzb"  # default: George

        def _call_api():
            client = ElevenLabs(api_key=settings.elevenlabs_api_key)
            audio_generator = client.text_to_speech.convert(
                voice_id=voice_id,
                text=text,
                model_id="eleven_multilingual_v2",
                output_format="mp3_44100_128",
            )
            return b"".join(audio_generator)

        audio_bytes = await asyncio.to_thread(_call_api)

        self._elevenlabs_chars_used += len(text)
        if self._elevenlabs_chars_used >= ELEVENLABS_WARN_THRESHOLD:
            logger.warning(
                f"ElevenLabs usage: {self._elevenlabs_chars_used}/{ELEVENLABS_MONTHLY_LIMIT} chars "
                f"({self._elevenlabs_chars_used / ELEVENLABS_MONTHLY_LIMIT * 100:.0f}%)"
            )
        else:
            logger.info(f"TTS (elevenlabs) synthesized {len(text)} chars -> {len(audio_bytes)} bytes")

        return audio_bytes

    def _split_sentences(self, text: str) -> list[str]:
        """Split text into sentences for streaming."""
        parts = re.split(r'(?<=[.!?])\s+', text.strip())
        return [p.strip() for p in parts if p.strip()]

    async def stream_tts(self, text: str) -> AsyncIterator[bytes]:
        """Yield audio bytes per sentence. Falls back to full synthesis for short text."""
        text = strip_for_tts(text)
        if not text.strip():
            return

        if len(text) < 100:
            audio = await self.synthesize(text)
            if audio:
                yield audio
            return

        lang = self._detect_language(text)
        provider = settings.tts_provider
        use_elevenlabs = (provider == "elevenlabs" or (provider == "auto" and settings.elevenlabs_api_key))

        sentences = self._split_sentences(text)
        # Batch into groups of up to 3 sentences to avoid too many requests
        batch_size = 3
        for i in range(0, len(sentences), batch_size):
            batch = " ".join(sentences[i:i + batch_size])
            try:
                if use_elevenlabs:
                    try:
                        audio = await self._synthesize_elevenlabs(batch)
                    except Exception:
                        audio = await self._synthesize_edge(batch, lang)
                else:
                    audio = await self._synthesize_edge(batch, lang)
                if audio:
                    yield audio
            except Exception as e:
                logger.error(f"TTS stream chunk failed: {e}")

    async def synthesize(self, text: str, lang: str = "") -> bytes:
        """Convert text to speech audio bytes (MP3)."""
        text = strip_for_tts(text)

        if not text.strip():
            return b""

        if not lang:
            lang = self._detect_language(text)

        provider = settings.tts_provider

        if provider == "elevenlabs":
            try:
                return await self._synthesize_elevenlabs(text)
            except Exception as e:
                logger.warning(f"ElevenLabs TTS failed, falling back to edge-tts: {e}")
                return await self._synthesize_edge(text, lang)

        if provider == "auto" and settings.elevenlabs_api_key:
            try:
                return await self._synthesize_elevenlabs(text)
            except Exception as e:
                logger.warning(f"ElevenLabs TTS failed, falling back to edge-tts: {e}")
                return await self._synthesize_edge(text, lang)

        try:
            return await self._synthesize_edge(text, lang)
        except Exception as e:
            logger.error(f"TTS failed: {e}")
            raise
