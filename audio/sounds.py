"""Sound effects for task completion, achievements, and notifications.

Supported events:
- task_complete: ✅ Task finished

Usage:
    from audio.sounds import play_sound
    await play_sound("task_complete")

Audio files are in the audio/ directory (any format: .mp3, .wav, etc.)
"""

import asyncio
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

AUDIO_DIR = Path(__file__).parent


async def play_sound(event: str) -> str:
    """Play a sound effect for the given event type.
    
    Args:
        event: Type of event (task_complete, etc.)
    
    Returns:
        str: Status message
    """
    # Try common formats
    for ext in [".mp3", ".wav", ".m4a", ".ogg"]:
        sound_file = AUDIO_DIR / f"{event}{ext}"
        if sound_file.exists():
            return await _play_windows(str(sound_file))
    
    logger.warning(f"Sound file not found for event: {event}")
    return f"Sound file not found: {event}"


async def _play_windows(file_path: str) -> str:
    """Play sound using Windows native API (winsound)."""
    
    def _work():
        try:
            import winsound
            winsound.PlaySound(file_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
            return f"🔊 Playing: {Path(file_path).name}"
        except ImportError:
            logger.error("winsound module not available")
            return "Error: winsound module not available"
        except Exception as e:
            logger.error(f"Error playing sound: {e}")
            return f"Error: {e}"
    
    return await asyncio.to_thread(_work)


def get_tool_definitions() -> list[dict]:
    """Return tool definitions for sound effects."""
    return [
        {
            "name": "play_sound",
            "description": "Play a sound effect (task_complete, achievement_unlock, error_alert, reminder)",
            "parameters": {
                "type": "object",
                "properties": {
                    "event": {
                        "type": "string",
                        "description": "Sound event type",
                    },
                },
                "required": ["event"],
            },
            "func": play_sound,
        },
    ]
