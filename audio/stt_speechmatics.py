import asyncio
import json
import logging
import httpx
from config import settings

logger = logging.getLogger(__name__)


class SpeechmaticsSTT:
    """STT using Speechmatics Batch API — high accuracy, supports auto language detection."""

    BASE_URL = "https://eu1.asr.api.speechmatics.com/v2"

    def __init__(self):
        self.api_key = settings.speechmatics_api_key

    async def transcribe(self, audio_bytes: bytes, filename: str = "voice.webm") -> str:
        """Transcribe audio bytes using Speechmatics Batch API."""
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                headers = {"Authorization": f"Bearer {self.api_key}"}

                # Submit transcription job
                config = json.dumps({
                    "type": "transcription",
                    "transcription_config": {
                        "language": "auto",
                        "operating_point": "enhanced",
                    },
                })
                resp = await client.post(
                    f"{self.BASE_URL}/jobs",
                    headers=headers,
                    files={"data_file": (filename, audio_bytes)},
                    data={"config": config},
                )
                resp.raise_for_status()
                job_id = resp.json()["id"]
                logger.info(f"Speechmatics job {job_id} submitted ({len(audio_bytes)} bytes)")

                # Poll for completion (max ~30s)
                for _ in range(60):
                    await asyncio.sleep(0.5)
                    status_resp = await client.get(
                        f"{self.BASE_URL}/jobs/{job_id}",
                        headers=headers,
                    )
                    status_resp.raise_for_status()
                    job = status_resp.json()["job"]
                    if job["status"] == "done":
                        break
                    if job["status"] == "rejected":
                        return "[STT Error: Job rejected by Speechmatics]"
                else:
                    return "[STT Error: Speechmatics timeout]"

                # Get plain text transcript
                transcript_resp = await client.get(
                    f"{self.BASE_URL}/jobs/{job_id}/transcript?format=txt",
                    headers=headers,
                )
                transcript_resp.raise_for_status()
                text = transcript_resp.text.strip()
                logger.info(f"Speechmatics transcribed {len(audio_bytes)} bytes -> {len(text)} chars")
                return text

        except httpx.HTTPStatusError as e:
            logger.error(f"Speechmatics HTTP error: {e.response.status_code} {e.response.text}")
            return f"[STT Error: Speechmatics {e.response.status_code}]"
        except Exception as e:
            logger.error(f"Speechmatics STT failed: {e}")
            return f"[STT Error: {e}]"
