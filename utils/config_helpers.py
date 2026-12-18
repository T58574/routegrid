"""Unified config helpers."""

import logging, os, re
from typing import Any

log = logging.getLogger(__name__)

_EVP = re.compile(r"\$?\{(\w+)\}")


def resolve_env_vars(v: str, w: bool = True, c: str = "") -> str:
    def r(m: re.Match) -> str:
        vn = m.group(1)
        val = os.environ.get(vn, "")
        if not val and w:
            ctx = f" (in {c})" if c else ""
            log.warning(f"Env var '{vn}' is empty or not set{ctx}")
        return val

    return _EVP.sub(r, v)


def resolve_env_vars_in_dict(d: dict[str, Any], c: str = "") -> dict[str, Any]:
    r = {}
    for k, v in d.items():
        if isinstance(v, str):
            r[k] = resolve_env_vars(v, c=c)
        elif isinstance(v, dict):
            r[k] = resolve_env_vars_in_dict(v, c=c)
        elif isinstance(v, list):
            r[k] = [
                resolve_env_vars(i, c=c) if isinstance(i, str) else i
                for i in v
            ]
        else:
            r[k] = v
    return r


def check_config_version(d: dict, e: int, f: str) -> bool:
    v = d.get("version")
    if v is None:
        log.info(f"{f}: no version field (assuming compatible)")
        return True
    if v != e:
        log.warning(
            f"{f}: version mismatch — expected {e}, got {v}. "
            f"Config may be incompatible with this NEXUS version."
        )
        return False
    return True
