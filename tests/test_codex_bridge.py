"""Tests for CodexBridge streaming edge cases."""

import asyncio
import json

import pytest

from core.codex_bridge import CodexBridge


class _FakeReader:
    def __init__(self, chunks: list[bytes]):
        self._chunks = list(chunks)

    async def read(self, _chunk_size: int) -> bytes:
        if not self._chunks:
            return b""
        return self._chunks.pop(0)


class _FakeProcess:
    def __init__(self, stdout: _FakeReader):
        self.stdout = stdout
        self.returncode = 0

    async def wait(self) -> int:
        return self.returncode


@pytest.mark.asyncio
async def test_stream_response_handles_large_json_event_without_newline_limit(
    monkeypatch,
):
    bridge = CodexBridge()
    bridge._cmd_prefix = ["codex"]

    large_event = json.dumps(
        {
            "type": "item.completed",
            "item": {
                "type": "command_execution",
                "command": "echo test",
                "aggregated_output": "x" * 100500,
                "status": "completed",
            },
        }
    ).encode("utf-8")
    message_event = json.dumps(
        {
            "type": "item.completed",
            "item": {"type": "message", "content": "done"},
        }
    ).encode("utf-8")

    fake_stdout = _FakeReader(
        [
            large_event[:50000],
            large_event[50000:] + b"\n" + message_event,
        ]
    )

    async def _fake_create_subprocess_exec(*_args, **_kwargs):
        return _FakeProcess(fake_stdout)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", _fake_create_subprocess_exec)

    events = [event async for event in bridge.stream_response("hello")]

    assert not [event for event in events if event["type"] == "error"]
    assert {"type": "tool", "name": "cmd:echo test"} in events
    assert {"type": "chunk", "data": "done"} in events
    assert events[-1]["type"] == "done"
