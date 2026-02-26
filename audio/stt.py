import logging
from groq import AsyncGroq
from config import settings

logger = logging.getLogger(__name__)


class SpeechToText:
    """STT using Groq Whisper - fast and free."""

    def __init__(self):
        self.client = AsyncGroq(api_key=settings.groq_api_key)
        self.model = "whisper-large-v3-turbo"

    async def transcribe(self, audio_bytes: bytes, filename: str = "voice.ogg") -> str:
        """Transcribe audio bytes to text using Groq Whisper."""
        try:
            transcription = await self.client.audio.transcriptions.create(
                file=(filename, audio_bytes),
                model=self.model,
                response_format="text",
            )

            text = transcription.strip() if isinstance(transcription, str) else str(transcription).strip()
            logger.info(f"STT transcribed {len(audio_bytes)} bytes -> {len(text)} chars")
            return text

        except Exception as e:
            logger.error(f"STT failed: {e}")
            return f"[STT Error: {e}]"
