"""Startup health check for LLM providers.

Prints a clear status table at boot so the user knows
which providers loaded, which were skipped (no key), and which failed.
"""

import logging
import os

from config import settings

logger = logging.getLogger(__name__)


def _resolve_api_key(api_key_env: str) -> str:
    """Check if an API key is available (non-empty)."""
    if not api_key_env:
        return ""
    attr = api_key_env.lower()
    return getattr(settings, attr, "") or os.environ.get(api_key_env, "")


def startup_health_check(config_data: dict) -> list[dict]:
    """Run a startup health check on all configured providers.

    Args:
        config_data: Raw parsed YAML dict with 'providers' key.

    Returns:
        List of dicts with keys: name, type, status, reason, models_count.
        status is one of: 'OK', 'SKIP', 'FAIL'.
    """
    providers = config_data.get("providers") or {}
    results: list[dict] = []

    for name, pconf in providers.items():
        ptype = pconf.get("type", "?")
        api_key_env = pconf.get("api_key_env", "")
        api_key = _resolve_api_key(api_key_env)

        models = pconf.get("models", {})
        model_count = sum(
            len(chains.get("heavy", [])) + len(chains.get("light", []))
            for chains in models.values()
        )

        if not api_key and api_key_env:
            results.append({
                "name": name,
                "type": ptype,
                "status": "SKIP",
                "reason": f"API key not set ({api_key_env})",
                "models_count": model_count,
            })
            continue

        # Check base_url template vars are resolvable
        base_url = pconf.get("base_url", "")
        if "{" in base_url:
            try:
                base_url.format_map(os.environ)
            except KeyError as e:
                results.append({
                    "name": name,
                    "type": ptype,
                    "status": "FAIL",
                    "reason": f"base_url has unresolved env var: {e}",
                    "models_count": model_count,
                })
                continue

        results.append({
            "name": name,
            "type": ptype,
            "status": "OK",
            "reason": "",
            "models_count": model_count,
        })

    return results


def format_health_report(results: list[dict]) -> str:
    """Format health check results as a human-readable table for logging."""
    if not results:
        return "No providers configured."

    lines = ["Provider Health Check:"]
    lines.append(f"  {'Provider':<16} {'Type':<20} {'Models':>6}  {'Status'}")
    lines.append(f"  {'-'*16} {'-'*20} {'-'*6}  {'-'*30}")

    ok_count = 0
    skip_count = 0
    fail_count = 0

    for r in results:
        status_icon = {
            "OK": "[OK]",
            "SKIP": "[SKIP]",
            "FAIL": "[FAIL]",
        }.get(r["status"], "[?]")

        reason = f" -- {r['reason']}" if r["reason"] else ""
        lines.append(
            f"  {r['name']:<16} {r['type']:<20} {r['models_count']:>6}  "
            f"{status_icon}{reason}"
        )

        if r["status"] == "OK":
            ok_count += 1
        elif r["status"] == "SKIP":
            skip_count += 1
        else:
            fail_count += 1

    lines.append(f"  Total: {ok_count} OK, {skip_count} skipped, {fail_count} failed")
    return "\n".join(lines)


def log_health_report(config_data: dict) -> list[dict]:
    """Run health check and log the results. Returns the results list."""
    results = startup_health_check(config_data)
    report = format_health_report(results)
    logger.info(report)

    # Warn individually for failures
    for r in results:
        if r["status"] == "FAIL":
            logger.warning(f"Provider '{r['name']}' FAILED: {r['reason']}")
        elif r["status"] == "SKIP":
            logger.info(f"Provider '{r['name']}' skipped: {r['reason']}")

    return results
