import logging
from config import settings

logger = logging.getLogger(__name__)


class GroqSTT:
    """STT using Groq Whisper — fast and free."""

    def __init__(self):
        from groq import AsyncGroq
        self.client = AsyncGroq(api_key=settings.groq_api_key)
        self.model = "whisper-large-v3-turbo"

    async def transcribe(self, audio_bytes: bytes, filename: str = "voice.webm") -> str:
        try:
            transcription = await self.client.audio.transcriptions.create(
                file=(filename, audio_bytes),
                model=self.model,
                response_format="text",
            )
            text = transcription.strip() if isinstance(transcription, str) else str(transcription).strip()
            logger.info(f"Groq STT: {len(audio_bytes)} bytes -> {len(text)} chars")
            return text
        except Exception as e:
            logger.error(f"Groq STT failed: {e}")
            return f"[STT Error: {e}]"


class STTManager:
    """Routes between STT providers (Groq Whisper / Speechmatics)."""

    def __init__(self):
        self._provider = settings.stt_provider
        self._groq = None
        self._speechmatics = None

        if settings.groq_api_key:
            self._groq = GroqSTT()
        if settings.speechmatics_api_key:
            from audio.stt_speechmatics import SpeechmaticsSTT
            self._speechmatics = SpeechmaticsSTT()

        # Fallback: if configured provider unavailable, use what's available
        if not self._get_backend():
            avail = self.available_providers()
            if avail:
                self._provider = avail[0]

    def _get_backend(self):
        if self._provider == "speechmatics" and self._speechmatics:
            return self._speechmatics
        if self._provider == "groq" and self._groq:
            return self._groq
        return None

    async def transcribe(self, audio_bytes: bytes, filename: str = "voice.webm") -> str:
        backend = self._get_backend()
        if not backend:
            return "[STT Error: No STT provider available]"
        return await backend.transcribe(audio_bytes, filename)

    @property
    def provider(self) -> str:
        return self._provider

    def set_provider(self, name: str):
        if name not in self.available_providers():
            raise ValueError(f"Provider '{name}' not available")
        self._provider = name

    def available_providers(self) -> list[str]:
        providers = []
        if self._groq:
            providers.append("groq")
        if self._speechmatics:
            providers.append("speechmatics")
        return providers


SpeechToText = STTManager
