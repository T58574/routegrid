#!/usr/bin/env python3
"""Test script for sound effects."""

import asyncio
from audio.sounds import play_sound

async def main():
    print("🔊 Testing sound effect: task_complete")
    print(f"File location: audio/task_complete.mp3")
    result = await play_sound("task_complete")
    print(f"Result: {result}")

if __name__ == "__main__":
    asyncio.run(main())
