"""Provider loader — reads models.yaml, creates provider instances."""

import logging
import os
from dataclasses import dataclass

import yaml
from dotenv import load_dotenv

from config import settings, get_config_path

# Load ALL .env vars into os.environ so new providers
# only need .env + models.yaml — zero Python changes
load_dotenv(override=False)
from providers.base import BaseProvider, TaskType  # noqa: E402
from providers.openai_provider import GenericOpenAIProvider, OpenAIProviderConfig  # noqa: E402
from providers.quirks import create_quirks  # noqa: E402

logger = logging.getLogger(__name__)

TASK_TYPE_MAP = {
    "chat": TaskType.CHAT,
    "coding": TaskType.CODING,
    "reasoning": TaskType.REASONING,
    "vision": TaskType.VISION,
}
VALID_TASKS = ("chat", "coding", "reasoning", "vision")


@dataclass
class ModelConfig:
    providers: dict  # raw provider configs from YAML
    routing: dict    # raw routing config from YAML
    model_metadata: dict  # legacy: model name -> {tier, context_window, capabilities}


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


def _collect_provider_models(models_dict: dict) -> set[str]:
    """Return unique model ids mentioned in provider model chains."""
    models: set[str] = set()
    for variants in (models_dict or {}).values():
        if not isinstance(variants, dict):
            continue
        for variant in ("heavy", "light"):
            for mid in variants.get(variant, []) or []:
                if isinstance(mid, str) and mid.strip():
                    models.add(mid.strip())
    return models


def _build_model_tiers(
    model_chains: dict[TaskType, list[str]],
    model_chains_light: dict[TaskType, list[str]],
) -> dict[str, int]:
    """Infer model tiers from chains (no model_metadata required).

    Heavy chains => tier 1 (strong).
    Light chains => tier 3 (cheap/fast).
    If a model appears in both, stronger tier wins (min tier value).
    """
    tiers: dict[str, int] = {}
    for chain in (model_chains or {}).values():
        for model in chain or []:
            if isinstance(model, str) and model.strip():
                tiers[model] = min(tiers.get(model, 3), 1)
    for chain in (model_chains_light or {}).values():
        for model in chain or []:
            if isinstance(model, str) and model.strip():
                tiers[model] = min(tiers.get(model, 3), 3)
    return tiers


def _extract_legacy_contexts(node, out: dict[str, int]) -> None:
    """Recursively collect model context windows from legacy/broken YAML trees."""
    if isinstance(node, dict):
        for key, val in node.items():
            if isinstance(val, dict):
                raw_ctx = val.get("context_window")
                if isinstance(raw_ctx, (int, float)) and int(raw_ctx) > 0:
                    out[str(key)] = int(raw_ctx)
                _extract_legacy_contexts(val, out)
            elif isinstance(val, list):
                _extract_legacy_contexts(val, out)
    elif isinstance(node, list):
        for item in node:
            _extract_legacy_contexts(item, out)


def _build_minimal_provider_config(
    provider_name: str,
    pconf: dict,
    global_contexts: dict[str, int],
) -> dict:
    models_cfg = pconf.get("models") or {}
    normalized_models: dict[str, dict[str, list[str]]] = {}
    referenced_models = _collect_provider_models(models_cfg)
    for task in VALID_TASKS:
        variants = models_cfg.get(task) or {}
        heavy = [str(x).strip() for x in (variants.get("heavy") or []) if str(x).strip()]
        light = [str(x).strip() for x in (variants.get("light") or []) if str(x).strip()]
        if heavy or light:
            normalized_models[task] = {"heavy": heavy, "light": light}

    # provider-local contexts have highest priority, then inferred legacy globals.
    model_contexts: dict[str, int] = {}
    for m, v in (pconf.get("model_contexts") or {}).items():
        try:
            iv = int(v)
        except (TypeError, ValueError):
            continue
        mid = str(m).strip()
        if mid and iv > 0:
            model_contexts[mid] = iv

    for model in referenced_models:
        if model in model_contexts:
            continue
        ctx = global_contexts.get(model)
        if isinstance(ctx, int) and ctx > 0:
            model_contexts[model] = ctx

    out = {
        "type": pconf.get("type", ""),
        "api_key_env": pconf.get("api_key_env", ""),
        "supports_streaming": bool(pconf.get("supports_streaming", False)),
        "supports_tools": bool(pconf.get("supports_tools", True)),
        "models": normalized_models,
        "model_contexts": model_contexts,
    }
    base_url = str(pconf.get("base_url", "") or "").strip()
    if base_url:
        out["base_url"] = base_url
    limits = pconf.get("limits") or {}
    if isinstance(limits, dict) and limits:
        out["limits"] = limits
    quirks = pconf.get("quirks") or []
    if isinstance(quirks, list) and quirks:
        out["quirks"] = quirks
    extra_headers = pconf.get("extra_headers") or {}
    if isinstance(extra_headers, dict) and extra_headers:
        out["extra_headers"] = extra_headers
    extra_body = pconf.get("extra_body") or {}
    if isinstance(extra_body, dict) and extra_body:
        out["extra_body"] = extra_body
    if str(out.get("type")) == "anthropic":
        out["max_tokens"] = int(pconf.get("max_tokens", 16384) or 16384)

    logger.info(
        "Minimal migration: provider '%s' -> %d model(s), %d context entries",
        provider_name,
        len(referenced_models),
        len(model_contexts),
    )
    return out


def to_minimal_config(data: dict) -> dict:
    """Convert arbitrary/legacy models.yaml dict to minimal schema.

    Minimal schema:
      providers.<name>.{type,api_key_env,base_url?,supports_*,limits?,quirks?,models,model_contexts}
      routing.<task>.{heavy,light}
    """
    providers = data.get("providers") or {}
    routing = data.get("routing") or {}

    legacy_contexts: dict[str, int] = {}
    for m, meta in (data.get("model_metadata") or {}).items():
        if not isinstance(meta, dict):
            continue
        ctx = meta.get("context_window")
        if isinstance(ctx, (int, float)) and int(ctx) > 0:
            legacy_contexts[str(m)] = int(ctx)
    _extract_legacy_contexts(data, legacy_contexts)

    new_providers: dict[str, dict] = {}
    for pname, pconf in providers.items():
        if isinstance(pconf, dict):
            new_providers[pname] = _build_minimal_provider_config(
                pname, pconf, legacy_contexts
            )

    new_routing: dict[str, dict[str, list[str]]] = {}
    for task in VALID_TASKS:
        entry = routing.get(task) or {}
        heavy = [str(x).strip() for x in (entry.get("heavy") or []) if str(x).strip()]
        light = [str(x).strip() for x in (entry.get("light") or []) if str(x).strip()]
        new_routing[task] = {"heavy": heavy, "light": light}

    return {
        "providers": new_providers,
        "routing": new_routing,
    }


_DEFAULT_CONFIG_PATH = str(get_config_path("models.yaml"))


def load_config(path: str = _DEFAULT_CONFIG_PATH) -> ModelConfig:
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if "providers" not in data:
        raise ValueError("models.yaml missing 'providers' key")
    if "routing" not in data:
        raise ValueError("models.yaml missing 'routing' key")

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
    legacy_metadata = config.model_metadata or {}

    for name, pconf in config.providers.items():
        ptype = pconf.get("type")
        api_key_env = pconf.get("api_key_env", "")
        api_key = _resolve_api_key(api_key_env) if api_key_env else ""

        if not api_key:
            logger.warning(f"Skipping provider '{name}': API key not set ({api_key_env}). "
                           f"Set {api_key_env} in .env to enable this provider.")
            continue

        model_chains, model_chains_light = _parse_model_chains(pconf.get("models", {}))
        provider_models = _collect_provider_models(pconf.get("models", {}))
        limits = pconf.get("limits") or {}
        provider_contexts: dict[str, int] = {}
        for m, v in (pconf.get("model_contexts") or {}).items():
            mid = str(m).strip()
            if not mid:
                continue
            try:
                iv = int(v)
            except (TypeError, ValueError):
                continue
            if iv > 0:
                provider_contexts[mid] = iv
        # Backward compatibility: use legacy model_metadata context where provider-specific
        # context is not explicitly set.
        for model in provider_models:
            if model in provider_contexts:
                continue
            ctx = (legacy_metadata.get(model) or {}).get("context_window")
            if isinstance(ctx, (int, float)) and int(ctx) > 0:
                provider_contexts[model] = int(ctx)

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
                base_url = resolve_env_vars(base_url, c=f"provider '{name}'")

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
                "limits": limits,
            }
            provider = AnthropicProvider(config=anthropic_cfg)

        else:
            logger.warning(f"Unknown provider type '{ptype}' for '{name}', skipping")
            continue

        provider.model_tiers = _build_model_tiers(model_chains, model_chains_light)
        # Keep model_metadata attribute for compatibility with code paths that still read it.
        provider.model_metadata = {
            model: {"context_window": provider_contexts[model]}
            for model in provider_contexts
        }
        provider.model_contexts = dict(provider_contexts)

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
    valid_tasks = {"chat", "coding", "reasoning", "vision"}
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
        for key in (
            "requests_per_minute",
            "requests_per_day",
            "tokens_per_minute",
            "tokens_per_day",
        ):
            value = meta.get(key)
            if value is not None and (not isinstance(value, int) or value <= 0):
                errors.append(f"model_metadata '{model}': {key} must be a positive integer")

    # provider.model_contexts validation (new minimal schema path)
    for pname, pconf in (data.get("providers") or {}).items():
        pctx = (pconf or {}).get("model_contexts", {})
        if pctx is None:
            continue
        if not isinstance(pctx, dict):
            errors.append(f"Provider '{pname}': model_contexts must be a mapping")
            continue
        for model, ctx in pctx.items():
            if not isinstance(ctx, (int, float)) or int(ctx) <= 0:
                errors.append(
                    f"Provider '{pname}': model_contexts['{model}'] must be a positive number"
                )

    return errors


def save_config(path: str, raw_yaml: str) -> None:
    """Write YAML string to config file."""
    with open(path, "w", encoding="utf-8") as f:
        f.write(raw_yaml)
    logger.info(f"Config saved to {path}")
