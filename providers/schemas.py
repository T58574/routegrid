"""Pydantic schemas for models.yaml validation.

Replaces ad-hoc dict checks with strict typed validation.
Used by loader.py on startup and by validate_config() for hot-reload.
"""

import logging
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

logger = logging.getLogger(__name__)

VALID_PROVIDER_TYPES = {"openai_compatible", "gemini", "anthropic"}
VALID_TASK_TYPES = {"chat", "coding", "reasoning", "vision"}
VALID_VARIANTS = {"heavy", "light"}
VALID_TIERS = {1, 2, 3}
VALID_CAPABILITIES = {
    "chat", "coding", "reasoning", "tools", "vision",
    "long_context",
}


# --- Model Metadata ---

class ModelMetadataEntry(BaseModel):
    """Legacy metadata entry (kept for backward compatibility)."""
    tier: int = 2
    context_window: int = 4096
    capabilities: list[str] = Field(default_factory=list)
    intelligence_score: int = 50
    input_price_per_1m: float = 0.0
    output_price_per_1m: float = 0.0
    requests_per_minute: int | None = None
    requests_per_day: int | None = None
    tokens_per_minute: int | None = None
    tokens_per_day: int | None = None

    @field_validator("tier")
    @classmethod
    def validate_tier(cls, v: int) -> int:
        if v not in VALID_TIERS:
            raise ValueError(f"tier must be one of {VALID_TIERS}, got {v}")
        return v

    @field_validator("context_window")
    @classmethod
    def validate_context_window(cls, v: int) -> int:
        if v <= 0:
            raise ValueError(f"context_window must be positive, got {v}")
        return v

    @field_validator(
        "requests_per_minute",
        "requests_per_day",
        "tokens_per_minute",
        "tokens_per_day",
    )
    @classmethod
    def validate_limit_value(cls, v: int | None) -> int | None:
        if v is not None and v <= 0:
            raise ValueError("must be positive")
        return v

    @field_validator("capabilities")
    @classmethod
    def validate_capabilities(cls, v: list[str]) -> list[str]:
        unknown = set(v) - VALID_CAPABILITIES
        if unknown:
            logger.warning(f"Unknown capabilities: {unknown} (allowed: {VALID_CAPABILITIES})")
        return v


# --- Provider config ---

class TaskModelChains(BaseModel):
    """Model chains for a single task type (e.g. chat)."""
    heavy: list[str] = Field(default_factory=list)
    light: list[str] = Field(default_factory=list)


class ProviderLimits(BaseModel):
    """Rate limits for a provider. All fields optional."""
    daily_requests: int | None = None
    daily_tokens: int | None = None
    tpm: int | None = None
    rpm: int | None = None
    daily_neurons: int | None = None

    model_config = {"extra": "allow"}


class ProviderConfig(BaseModel):
    type: str
    base_url: str = ""
    api_key_env: str = ""
    supports_streaming: bool = False
    supports_tools: bool = True
    limits: ProviderLimits = Field(default_factory=ProviderLimits)
    quirks: list[str] = Field(default_factory=list)
    extra_headers: dict[str, str] = Field(default_factory=dict)
    extra_body: dict[str, Any] = Field(default_factory=dict)
    models: dict[str, TaskModelChains] = Field(default_factory=dict)
    model_contexts: dict[str, int] = Field(default_factory=dict)
    # Anthropic-specific
    max_tokens: int = 16384
    name: str = ""  # Set from the key in providers dict

    @field_validator("type")
    @classmethod
    def validate_type(cls, v: str) -> str:
        if v not in VALID_PROVIDER_TYPES:
            raise ValueError(f"Unknown provider type '{v}' (valid: {VALID_PROVIDER_TYPES})")
        return v

    @field_validator("models")
    @classmethod
    def validate_model_tasks(cls, v: dict[str, TaskModelChains]) -> dict[str, TaskModelChains]:
        unknown = set(v.keys()) - VALID_TASK_TYPES
        if unknown:
            logger.warning(f"Unknown task types in models: {unknown}")
        return v

    @field_validator("model_contexts")
    @classmethod
    def validate_model_contexts(cls, v: dict[str, int]) -> dict[str, int]:
        bad = [k for k, val in (v or {}).items() if not isinstance(val, int) or val <= 0]
        if bad:
            raise ValueError(f"model_contexts values must be positive ints, bad keys: {bad}")
        return v


# --- Routing ---

class RoutingEntry(BaseModel):
    heavy: list[str] = Field(default_factory=list)
    light: list[str] = Field(default_factory=list)


# --- Top-level config ---

class ModelsConfig(BaseModel):
    """Full schema for models.yaml."""
    version: int = 1
    providers: dict[str, ProviderConfig]
    routing: dict[str, RoutingEntry]
    model_metadata: dict[str, ModelMetadataEntry] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_routing_references(self) -> "ModelsConfig":
        """Ensure routing only references defined providers."""
        provider_names = set(self.providers.keys())
        errors: list[str] = []
        for task, entry in self.routing.items():
            if task not in VALID_TASK_TYPES:
                errors.append(f"Routing: unknown task type '{task}'")
            for variant in ("heavy", "light"):
                for pname in getattr(entry, variant, []):
                    if pname not in provider_names:
                        errors.append(f"Routing '{task}/{variant}': unknown provider '{pname}'")
        if errors:
            logger.warning("Config validation warnings:\n  " + "\n  ".join(errors))
        return self


def validate_models_yaml(data: dict) -> tuple[ModelsConfig | None, list[str]]:
    """Validate a parsed YAML dict against the schema.

    Returns (config, errors). If errors is non-empty, config may be None.
    """
    errors: list[str] = []
    try:
        config = ModelsConfig(**data)
        return config, errors
    except Exception as e:
        # Extract readable error messages from Pydantic ValidationError
        if hasattr(e, "errors"):
            for err in e.errors():
                loc = " -> ".join(str(x) for x in err["loc"])
                errors.append(f"{loc}: {err['msg']}")
        else:
            errors.append(str(e))
        return None, errors
