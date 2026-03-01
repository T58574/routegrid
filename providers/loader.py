import logging
import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import load_dotenv

from config import settings, get_config_path

# Load ALL .env vars into os.environ so new providers
# only need .env + models.yaml — zero Python changes
load_dotenv(override=False)
from providers.base import BaseProvider, TaskType
from providers.openai_provider import GenericOpenAIProvider, OpenAIProviderConfig
from providers.quirks import create_quirks

logger = logging.getLogger(__name__)

TASK_TYPE_MAP = {
    "chat": TaskType.CHAT,
    "coding": TaskType.CODING,
    "reasoning": TaskType.REASONING,
    "vision": TaskType.VISION,
    "stt": TaskType.STT,
}


@dataclass
class ModelConfig:
    providers: dict  # raw provider configs from YAML
    routing: dict    # raw routing config from YAML
    model_metadata: dict  # model name -> {tier, context_window, capabilities}


def _resolve_api_key(api_key_env: str) -> str:
    attr = api_key_env.lower()
    return getattr(settings, attr, "") or os.environ.get(api_key_env, "")


def _parse_model_chains(models_dict: dict) -> tuple[dict, dict]:
    """Convert YAML models section into (heavy_chains, light_chains) keyed by TaskType."""
    heavy: dict[TaskType, list[str]] = {}
    light: dict[TaskType, list[str]] = {}
    for task_str, variants in (models_dict or {}).items():
        task_type = TASK_TYPE_MAP.get(task_str)
        if task_type is None:
            continue
        heavy[task_type] = variants.get("heavy", [])
        light[task_type] = variants.get("light", [])
    return heavy, light


_DEFAULT_CONFIG_PATH = str(get_config_path("models.yaml"))


def load_config(path: str = _DEFAULT_CONFIG_PATH) -> ModelConfig:
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if "providers" not in data:
        raise ValueError(f"models.yaml missing 'providers' key")
    if "routing" not in data:
        raise ValueError(f"models.yaml missing 'routing' key")

    # Pydantic schema validation (warnings, not fatal)
    try:
        from providers.schemas import validate_models_yaml
        _, schema_errors = validate_models_yaml(data)
        if schema_errors:
            logger.warning("models.yaml schema issues:\n  " + "\n  ".join(schema_errors))
    except Exception as e:
        logger.debug(f"Schema validation skipped: {e}")

    # Startup health report
    try:
        from providers.health import log_health_report
        log_health_report(data)
    except Exception as e:
        logger.debug(f"Health check skipped: {e}")

    return ModelConfig(
        providers=data["providers"],
        routing=data["routing"],
        model_metadata=data.get("model_metadata", {}),
    )


def create_providers(config: ModelConfig) -> list[BaseProvider]:
    providers: list[BaseProvider] = []

    for name, pconf in config.providers.items():
        ptype = pconf.get("type")
        api_key_env = pconf.get("api_key_env", "")
        api_key = _resolve_api_key(api_key_env) if api_key_env else ""

        if not api_key:
            logger.warning(f"Skipping provider '{name}': API key not set ({api_key_env}). "
                           f"Set {api_key_env} in .env to enable this provider.")
            continue

        model_chains, model_chains_light = _parse_model_chains(pconf.get("models", {}))
        limits = pconf.get("limits") or {}

        if ptype == "openai_compatible":
            quirk_names = pconf.get("quirks", [])
            # Auto-add limit-based quirks based on limits present
            if "daily_requests" in limits and "daily_request_tracker" not in quirk_names:
                quirk_names = list(quirk_names) + ["daily_request_tracker"]
            if "daily_tokens" in limits and "daily_token_tracker" not in quirk_names:
                quirk_names = list(quirk_names) + ["daily_token_tracker"]
            if "tpm" in limits and "tpm_tracker" not in quirk_names:
                quirk_names = list(quirk_names) + ["tpm_tracker"]

            quirk_instances = create_quirks(quirk_names, limits)

            base_url = pconf.get("base_url", "")
            if "{" in base_url or "${" in base_url:
                from utils.config_helpers import resolve_env_vars
                base_url = resolve_env_vars(base_url, context=f"provider '{name}'")

            provider_config = OpenAIProviderConfig(
                name=name,
                base_url=base_url,
                api_key=api_key,
                supports_streaming=pconf.get("supports_streaming", False),
                supports_tools=pconf.get("supports_tools", True),
                model_chains=model_chains,
                model_chains_light=model_chains_light,
                extra_headers=pconf.get("extra_headers") or {},
                extra_body=pconf.get("extra_body") or {},
                quirks=quirk_instances,
                limits=limits,
            )
            provider = GenericOpenAIProvider(provider_config)

        elif ptype == "gemini":
            from providers.gemini_provider import GeminiProvider
            gemini_cfg = {
                "model_chains": model_chains,
                "model_chains_light": model_chains_light,
                "limits": limits,
            }
            provider = GeminiProvider(config=gemini_cfg)

        elif ptype == "anthropic":
            from providers.anthropic_provider import AnthropicProvider
            anthropic_cfg = {
                "name": name,
                "api_key": api_key,
                "model_chains": model_chains,
                "model_chains_light": model_chains_light,
                "supports_streaming": pconf.get("supports_streaming", True),
                "supports_tools": pconf.get("supports_tools", True),
                "max_tokens": pconf.get("max_tokens", 16384),
            }
            provider = AnthropicProvider(config=anthropic_cfg)

        else:
            logger.warning(f"Unknown provider type '{ptype}' for '{name}', skipping")
            continue

        provider.model_tiers = {name: meta.get("tier", 2) for name, meta in config.model_metadata.items()}
        provider.model_metadata = config.model_metadata

        n_chains = len(model_chains)
        logger.info(f"Loaded provider: {name} ({ptype}) with {n_chains} model chain(s)")
        providers.append(provider)

    return providers


def get_routing_table(config: ModelConfig) -> tuple[dict, dict]:
    """Return (routing_table_heavy, routing_table_light) as dict[TaskType, list[str]]."""
    heavy: dict[TaskType, list[str]] = {}
    light: dict[TaskType, list[str]] = {}

    for task_str, variants in config.routing.items():
        task_type = TASK_TYPE_MAP.get(task_str)
        if task_type is None:
            continue
        heavy[task_type] = variants.get("heavy", [])
        light[task_type] = variants.get("light", [])

    return heavy, light


def reload_config(path: str = _DEFAULT_CONFIG_PATH) -> ModelConfig:
    logger.info(f"Reloading model config from {path}")
    return load_config(path)


def validate_config(raw_yaml: str) -> list[str]:
    """Validate YAML string. Returns list of error messages (empty = valid)."""
    errors: list[str] = []
    try:
        data = yaml.safe_load(raw_yaml)
    except yaml.YAMLError as e:
        return [f"YAML syntax error: {e}"]

    if not isinstance(data, dict):
        return ["Root must be a YAML mapping"]
    if "providers" not in data:
        errors.append("Missing required key: 'providers'")
    if "routing" not in data:
        errors.append("Missing required key: 'routing'")

    valid_types = {"openai_compatible", "gemini", "anthropic"}
    for name, pconf in (data.get("providers") or {}).items():
        if not isinstance(pconf, dict):
            errors.append(f"Provider '{name}' must be a mapping")
            continue
        ptype = pconf.get("type")
        if ptype not in valid_types:
            errors.append(f"Provider '{name}': unknown type '{ptype}' (valid: {valid_types})")

    provider_names = set((data.get("providers") or {}).keys())
    valid_tasks = {"chat", "coding", "reasoning", "vision", "stt"}
    for task, variants in (data.get("routing") or {}).items():
        if task not in valid_tasks:
            errors.append(f"Routing: unknown task type '{task}'")
        if isinstance(variants, dict):
            for variant_name, plist in variants.items():
                if variant_name not in ("heavy", "light"):
                    errors.append(f"Routing '{task}': unknown variant '{variant_name}'")
                for pname in (plist or []):
                    if pname not in provider_names:
                        errors.append(f"Routing '{task}/{variant_name}': unknown provider '{pname}'")

    for model, meta in (data.get("model_metadata") or {}).items():
        if not isinstance(meta, dict):
            errors.append(f"model_metadata '{model}': must be a mapping")
            continue
        tier = meta.get("tier")
        if tier is not None and tier not in (1, 2, 3):
            errors.append(f"model_metadata '{model}': tier must be 1, 2, or 3")

    return errors


def save_config(path: str, raw_yaml: str) -> None:
    """Write YAML string to config file."""
    with open(path, "w", encoding="utf-8") as f:
        f.write(raw_yaml)
    logger.info(f"Config saved to {path}")
