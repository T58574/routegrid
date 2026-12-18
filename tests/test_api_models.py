"""Tests for Pydantic request models (interfaces/api/models.py)."""

import pytest
from pydantic import ValidationError

from interfaces.api.models import (
    SetWorkspaceRequest,
    GitPushRequest,
    ToggleHookRequest,
    CreateHookRequest,
    RegisterProjectRequest,
    SetBudgetLimitRequest,
    CreateMacroRequest,
    CopilotCompleteRequest,
    StoreFactRequest,
)


# --- CreateHookRequest ---


def test_create_hook_valid():
    req = CreateHookRequest(name="my_hook", event="pre_tool_use", code="pass")
    assert req.name == "my_hook"


def test_create_hook_invalid_name():
    with pytest.raises(ValidationError):
        CreateHookRequest(name="My-Hook!", event="pre_tool_use", code="pass")


def test_create_hook_empty_code():
    with pytest.raises(ValidationError):
        CreateHookRequest(name="hook", event="pre_tool_use", code="")


def test_create_hook_name_traversal():
    with pytest.raises(ValidationError):
        CreateHookRequest(name="../etc/passwd", event="pre_tool_use", code="pass")


# --- SetWorkspaceRequest ---


def test_workspace_empty_path():
    with pytest.raises(ValidationError):
        SetWorkspaceRequest(path="")


def test_workspace_valid():
    req = SetWorkspaceRequest(path="C:/Projects/test")
    assert req.path == "C:/Projects/test"


# --- GitPushRequest ---


def test_git_push_defaults():
    req = GitPushRequest()
    assert req.message == ""


def test_git_push_long_message():
    with pytest.raises(ValidationError):
        GitPushRequest(message="x" * 201)


# --- SetBudgetLimitRequest ---


def test_budget_negative():
    with pytest.raises(ValidationError):
        SetBudgetLimitRequest(provider="openai", day_limit_usd=-1.0)


def test_budget_valid():
    req = SetBudgetLimitRequest(
        provider="openai", day_limit_usd=5.0, month_limit_usd=50.0
    )
    assert req.provider == "openai"


# --- StoreFactRequest ---


def test_fact_confidence_bounds():
    with pytest.raises(ValidationError):
        StoreFactRequest(subject="test", relation="is", value="ok", confidence=1.5)


def test_fact_valid():
    req = StoreFactRequest(subject="Python", relation="is", value="a language")
    assert req.confidence == 0.8  # default


# --- ToggleHookRequest ---


def test_toggle_requires_bool():
    with pytest.raises(ValidationError):
        ToggleHookRequest(enabled="maybe")


# --- CreateMacroRequest ---


def test_macro_defaults():
    req = CreateMacroRequest(name="test")
    assert req.active is True
    assert req.actions == []
    assert req.trigger_phrase == ""
