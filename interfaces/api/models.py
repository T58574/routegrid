"""Pydantic request models for API endpoints."""

from pydantic import BaseModel, Field
from typing import Any


# --- System ---


class SetWorkspaceRequest(BaseModel):
    path: str = Field(min_length=1)


class GitPushRequest(BaseModel):
    message: str = Field(default="", max_length=200)


class ToggleHookRequest(BaseModel):
    enabled: bool


class CreateHookRequest(BaseModel):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=50)
    event: str = Field(min_length=1)
    code: str = Field(min_length=1, max_length=10000)


class RegisterProjectRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    git_path: str = Field(min_length=1)


# --- Budget ---


class SetBudgetLimitRequest(BaseModel):
    provider: str = Field(min_length=1)
    day_limit_usd: float = Field(default=0.0, ge=0)
    month_limit_usd: float = Field(default=0.0, ge=0)


# --- Macros ---


class CreateMacroRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    trigger_phrase: str = Field(default="", max_length=200)
    actions: list[dict[str, Any]] = Field(default_factory=list)
    active: bool = True


class PatchMacroRequest(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    trigger_phrase: str | None = Field(default=None, max_length=200)
    actions: list[dict[str, Any]] | None = None
    active: bool | None = None


# --- Copilot ---


class CopilotCompleteRequest(BaseModel):
    context_type: str = Field(default="note")
    full_text: str = Field(default="", max_length=100000)
    cursor_position: int | None = None
    instruction: str = Field(default="", max_length=500)


# --- Logs ---


class LogsFixRequest(BaseModel):
    error: str = Field(min_length=1, max_length=5000)
    context: str = Field(default="", max_length=10000)


# --- Content/Memory ---


class StoreFactRequest(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    relation: str = Field(min_length=1, max_length=100)
    value: str = Field(min_length=1, max_length=1000)
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)


class CoreMemoryUpdateRequest(BaseModel):
    key: str = Field(min_length=1, max_length=100)
    value: str = Field(max_length=5000)
