import pytest

from core.multi_orchestrator import AgentSpec, MultiOrchestrator


class _DummyRouter:
    def __init__(self):
        self.providers = {}


def _build_orchestrator() -> MultiOrchestrator:
    return MultiOrchestrator(
        router=_DummyRouter(), roles_path="data/orchestrator_roles.yaml"
    )


@pytest.mark.asyncio
async def test_preflight_clears_invalid_claude_models():
    mo = _build_orchestrator()
    agents = [
        AgentSpec(
            id="a1",
            name="Claude Agent",
            backend="claude_code_cli",
            role="builder",
            model="bad model id",
        )
    ]
    cli_settings = {"claude_model": "??invalid??"}

    sanitized, warnings = await mo._preflight_sanitize_agents(agents, cli_settings)

    assert sanitized[0].model == ""
    assert cli_settings["claude_model"] == ""
    assert any("invalid Claude model id" in w for w in warnings)
    assert any("default Claude model" in w for w in warnings)


@pytest.mark.asyncio
async def test_heavy_smoke_retries_with_default_on_invalid_model(monkeypatch):
    mo = _build_orchestrator()
    agents = [
        AgentSpec(
            id="c1",
            name="Codex 1",
            backend="codex_cli",
            role="builder",
            model="codex-bad-model",
        ),
        AgentSpec(
            id="c2",
            name="Codex 2",
            backend="codex_cli",
            role="reviewer",
            model="codex-bad-model",
        ),
    ]
    cli_settings = {
        "codex_model": "codex-bad-model",
        "codex_sandbox": "workspace-write",
        "codex_approval": "never",
        "codex_working_dir": "",
    }
    calls: list[tuple[str, str]] = []

    async def _fake_exec(agent, prompt, settings, retries=1):
        calls.append((agent.backend, agent.model))
        if agent.model:
            return "[ERROR: invalid model]", {
                "provider": "error",
                "error_kind": "invalid_model",
                "error_message": "invalid model id",
            }
        return "SMOKE_OK", {
            "provider": "codex-cli",
            "model": "codex-default",
            "input_tokens": 0,
            "output_tokens": 1,
        }

    monkeypatch.setattr(mo, "_execute_agent_with_timeout", _fake_exec)

    sanitized, warnings, failures = await mo._preflight_smoke_heavy_agents(
        "orchestration", agents, cli_settings
    )

    assert not failures
    assert len(calls) == 2  # first with invalid model, second with backend default
    assert cli_settings["codex_model"] == ""
    assert all(a.model == "" for a in sanitized)
    assert any("retrying with backend default model" in w for w in warnings)


@pytest.mark.asyncio
async def test_run_stream_fails_fast_when_heavy_smoke_fails(monkeypatch):
    mo = _build_orchestrator()
    agents = [
        {
            "id": "a1",
            "name": "Dev",
            "backend": "claude_code_cli",
            "role": "builder",
            "model": "sonnet",
        },
        {
            "id": "a2",
            "name": "QA",
            "backend": "claude_code_cli",
            "role": "validator",
            "model": "sonnet",
        },
    ]

    async def _fake_exec(agent, prompt, settings, retries=1):
        return "[ERROR: smoke timeout]", {
            "provider": "error",
            "error_kind": "timeout",
            "error_message": "Timed out after 45s",
        }

    monkeypatch.setattr(mo, "_execute_agent_with_timeout", _fake_exec)

    events = [
        event
        async for event in mo.run_stream(
            mode="orchestration",
            goal="Fix orchestrator reliability issues",
            agents=agents,
            cli_settings={"claude_model": "sonnet"},
        )
    ]

    assert events
    assert events[-1]["type"] == "error"
    assert "Run failed: no agent produced a successful output." in events[-1]["message"]
    assert all(event.get("type") != "run_started" for event in events)


def test_normalize_agents_uses_backend_timeout_defaults():
    mo = _build_orchestrator()
    specs = mo._normalize_agents(
        [
            {"id": "p", "name": "P", "backend": "provider_api", "role": "analyst"},
            {"id": "c", "name": "C", "backend": "claude_code_cli", "role": "builder"},
            {"id": "x", "name": "X", "backend": "codex_cli", "role": "builder"},
            {"id": "u", "name": "U", "backend": "cursor_cli", "role": "builder"},
            {
                "id": "e",
                "name": "E",
                "backend": "provider_api",
                "role": "builder",
                "timeout": 420,
            },
        ]
    )

    assert specs[0].timeout == 150
    assert specs[1].timeout == 180
    assert specs[2].timeout == 180
    assert specs[3].timeout == 180
    assert specs[4].timeout == 300


def test_classify_chunk_longer_than_limit_as_prompt_overflow():
    mo = _build_orchestrator()
    assert (
        mo._classify_error_message("Separator is found, but chunk is longer than limit")
        == "prompt_overflow"
    )


def test_codex_compaction_inserts_chunk_separators_for_long_single_block():
    mo = _build_orchestrator()
    compacted = mo._compact_prompt_for_heavy_backend("codex_cli", "A" * 1800)
    assert "\n\n---\n\n" in compacted


@pytest.mark.asyncio
async def test_execute_agent_retries_with_prompt_compaction_on_overflow(monkeypatch):
    mo = _build_orchestrator()
    agent = AgentSpec(
        id="x1",
        name="Codex Agent",
        backend="codex_cli",
        role="builder",
        timeout=30,
    )
    observed_prompts: list[str] = []

    async def _fake_execute(active_agent, prompt, cli_settings):
        observed_prompts.append(prompt)
        if len(observed_prompts) == 1:
            raise RuntimeError("Separator is not found, and chunk exceed the limit")
        return "ok", {
            "provider": "codex-cli",
            "model": "codex-default",
            "tools": [],
            "input_tokens": 0,
            "output_tokens": 1,
        }

    monkeypatch.setattr(mo, "_execute_agent", _fake_execute)

    output, meta = await mo._execute_agent_with_timeout(
        agent,
        "A" * 7000,
        {},
        retries=1,
    )

    assert output == "ok"
    assert len(observed_prompts) == 2
    assert len(observed_prompts[1]) < len(observed_prompts[0])
    assert meta.get("used_prompt_compaction_fallback") is True


@pytest.mark.asyncio
async def test_execute_agent_retries_when_prompt_shape_changes_without_shrinking(
    monkeypatch,
):
    mo = _build_orchestrator()
    agent = AgentSpec(
        id="x1b",
        name="Codex Agent",
        backend="codex_cli",
        role="builder",
        timeout=30,
    )
    observed_prompts: list[str] = []

    async def _fake_execute(active_agent, prompt, cli_settings):
        observed_prompts.append(prompt)
        if len(observed_prompts) == 1:
            raise RuntimeError("Separator is not found, and chunk exceed the limit")
        return "ok", {
            "provider": "codex-cli",
            "model": "codex-default",
            "tools": [],
            "input_tokens": 0,
            "output_tokens": 1,
        }

    monkeypatch.setattr(mo, "_execute_agent", _fake_execute)

    # Below total codex limit, but a single giant line still causes separator overflow.
    output, meta = await mo._execute_agent_with_timeout(
        agent,
        "A" * 1800,
        {},
        retries=1,
    )

    assert output == "ok"
    assert len(observed_prompts) == 2
    assert observed_prompts[1] != observed_prompts[0]
    assert "\n" in observed_prompts[1]
    assert meta.get("used_prompt_compaction_fallback") is True


@pytest.mark.asyncio
async def test_execute_agent_uses_codex_emergency_prompt_after_second_overflow(
    monkeypatch,
):
    mo = _build_orchestrator()
    agent = AgentSpec(
        id="x1c",
        name="Codex Agent",
        backend="codex_cli",
        role="builder",
        timeout=30,
    )
    observed_prompts: list[str] = []

    async def _fake_execute(active_agent, prompt, cli_settings):
        observed_prompts.append(prompt)
        if len(observed_prompts) <= 2:
            raise RuntimeError("Separator is found, but chunk is longer than limit")
        return "ok", {
            "provider": "codex-cli",
            "model": "codex-default",
            "tools": [],
            "input_tokens": 0,
            "output_tokens": 1,
        }

    monkeypatch.setattr(mo, "_execute_agent", _fake_execute)

    output, meta = await mo._execute_agent_with_timeout(
        agent,
        "A" * 2600,
        {},
        retries=1,
    )

    assert output == "ok"
    assert len(observed_prompts) == 3
    assert "Prompt was emergency-compacted" in observed_prompts[2]
    assert meta.get("used_prompt_compaction_fallback") is True


@pytest.mark.asyncio
async def test_run_codex_agent_compacts_full_prompt_with_system(monkeypatch):
    mo = _build_orchestrator()
    captured_messages: list[str] = []

    class _FakeCodexBridge:
        def __init__(self, **kwargs):
            pass

        async def stream_response(self, message):
            captured_messages.append(message)
            yield {"type": "chunk", "data": "done"}
            yield {"type": "done", "model": "codex-default"}

    monkeypatch.setattr("core.multi_orchestrator.CodexBridge", _FakeCodexBridge)

    agent = AgentSpec(
        id="x2",
        name="Codex Agent",
        backend="codex_cli",
        role="builder",
    )
    system_prompt = "S" * 5000
    prompt = "P" * 2000

    output, meta = await mo._run_codex_agent(
        agent=agent,
        prompt=prompt,
        system_prompt=system_prompt,
        cli_settings={},
    )

    assert output == "done"
    assert meta["provider"] == "codex-cli"
    assert captured_messages
    assert len(captured_messages[0]) <= 5200
