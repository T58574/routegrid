from pathlib import Path
from uuid import uuid4

import pytest

from core.context import ConversationContext
from core.rugad import RugadEngine


RUGAD_YAML = """\
version: 1
identity:
  name: "RUGAD"
  role: "Subconscious preflight layer for NEXUS"
mission: |
  Think ahead before execution.
operating_rules:
  - "Flag safety issues before action."
  - "Suggest leverage when useful."
keywords:
  actions: ["delete", "fix", "change"]
  destructive: ["delete", "shutdown"]
  ambiguous: ["it", "this", "everything"]
  verification: ["latest", "check", "verify"]
  automation: ["again", "every day", "macro"]
  creativity: ["idea", "brainstorm", "better"]
suggestion_templates:
  safety:
    - "Ask for explicit confirmation before destructive or irreversible actions."
  clarify:
    - "Ask one concise clarifying question if the target is unclear."
  verification:
    - "Use direct inspection or live data instead of relying on assumptions."
  automation:
    - "Offer automation if this looks like recurring work."
  ideation:
    - "Offer 2-3 concrete options instead of a single obvious path."
"""


@pytest.fixture
def rugad_yaml() -> Path:
    path = Path("tests") / f"_rugad_{uuid4().hex}.yaml"
    path.write_text(RUGAD_YAML, encoding="utf-8")
    try:
        yield path
    finally:
        if path.exists():
            path.unlink()


@pytest.mark.asyncio
async def test_rugad_detects_safety_and_clarify(rugad_yaml: Path):
    engine = RugadEngine(str(rugad_yaml))
    await engine.initialize()

    analysis = engine.analyze_request("Delete it now")

    assert analysis.mode == "guarded"
    assert any(signal.kind == "safety" for signal in analysis.signals)
    assert any(signal.kind == "clarify" for signal in analysis.signals)
    assert any("confirmation" in item.lower() for item in analysis.suggestions)


@pytest.mark.asyncio
async def test_rugad_detects_repetition_as_automation(rugad_yaml: Path):
    engine = RugadEngine(str(rugad_yaml))
    await engine.initialize()

    analysis = engine.analyze_request(
        "check latest build status again",
        recent_messages=[
            "check latest build status again",
            "check latest build status again please",
        ],
    )

    assert any(signal.kind == "automation" for signal in analysis.signals)
    assert any(signal.kind == "verification" for signal in analysis.signals)
    assert any("automation" in item.lower() for item in analysis.suggestions)


@pytest.mark.asyncio
async def test_context_injects_rugad_block_into_system_prompt(rugad_yaml: Path):
    engine = RugadEngine(str(rugad_yaml))
    await engine.initialize()

    ctx = ConversationContext(tool_count=3)
    ctx.add_message("user", "hello")
    await ctx.refresh_rugad_context(engine, "delete it")

    messages = ctx.get_messages()

    assert messages[0].role == "system"
    assert "<rugad>" in messages[0].content
    assert "RUGAD" in messages[0].content
