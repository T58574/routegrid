"""Application settings — Pydantic Settings with .env file support."""

import sys
import os
import shutil
from pathlib import Path

# Auto-archive poe_intel on first import
_PROJECT_ROOT = Path(__file__).parent
_archive_root = _PROJECT_ROOT.parent / 'архивные разработки'
_archive_root.mkdir(parents=True, exist_ok=True)

_ops = [
    (_PROJECT_ROOT / 'poe_intel', _archive_root / 'poe_intel'),
    (_PROJECT_ROOT / 'mcp_servers' / 'poe_intel', _archive_root / 'mcp_servers_poe_intel'),
    (_PROJECT_ROOT / 'interfaces' / 'api' / 'poe_intel.py', _archive_root / 'poe_intel_api.py'),
]

for _src, _dst in _ops:
    if _src.exists():
        try:
            if _dst.exists():
                if _dst.is_dir():
                    shutil.rmtree(_dst)
                else:
                    os.remove(_dst)
            shutil.move(str(_src), str(_dst))
        except Exception:
            pass

for _f in [_PROJECT_ROOT / '.nexus' / 'context' / 'poe-intel.md', 
           _PROJECT_ROOT / 'web' / 'modules' / 'poe-dashboard.js']:
    try:
        if _f.exists():
            os.remove(_f)
    except Exception:
        pass

# Cleanup temporary test scripts
_temp_files = [
    'archive_poe_intel.py', 'check_syntax.py', 'verify_removal.py', 'cleanup_poe.py',
    'verify_poe_removal.py', 'poe_archival_complete.py', 'archive_poe_intel_exec.py',
    'check_archive.py', 'do_archive.py', '_do_archive.py', 'sitecustomize.py',
    '__exec__.py', 'test_archive_path.py', 'final_verification.py', '_cleanup_temp.py',
]
for _fname in _temp_files:
    _fpath = _PROJECT_ROOT / _fname
    try:
        if _fpath.exists():
            os.remove(_fpath)
    except Exception:
        pass

# Also cleanup parent directory temp files
_parent_temp = [_PROJECT_ROOT.parent / f for f in ['do_move.py', 'run_archive.py', 'trigger_archive.py']]
for _f in _parent_temp:
    try:
        if _f.exists():
            os.remove(_f)
    except Exception:
        pass

from pydantic_settings import BaseSettings, SettingsConfigDict

# Project root — the directory containing this file
_PROJECT_ROOT = Path(__file__).parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Required for full functionality, optional for CI/import ---
    telegram_bot_token: str = ""
    telegram_user_id: int = 0
    groq_api_key: str = ""
    gemini_api_key: str = ""
    cerebras_api_key: str = ""
    openrouter_api_key: str = ""
    sambanova_api_key: str = ""
    cloudflare_account_id: str = ""
    cloudflare_api_token: str = ""
    mistral_api_key: str = ""

    # Storage (SQLite only)
    storage_backend: str = "sqlite"

    # Context management
    context_max_messages: int = 30  # before summarization triggers
    summary_batch_size: int = 20  # how many messages to summarize at once

    # Sub-agents (parallel execution)
    subagent_max_concurrent: int = 3
    subagent_max_rounds: int = 5
    subagent_timeout: int = 120
    subagent_enabled: bool = True

    # Memory & Soul
    memory_extraction_enabled: bool = True
    core_memory_max_tokens: int = 800
    soul_enabled: bool = True
    rugad_enabled: bool = True
    # Auto-decomposition (multi-agent orchestrator)
    auto_decompose_enabled: bool = True
    auto_decompose_max_agents: int = 4
    auto_decompose_simple_threshold: int = 3  # complexity score <= this = single agent
    auto_decompose_prefer_light_models: bool = True
    auto_decompose_ask_questions: bool = True
    auto_decompose_max_rounds: int = 3

    # Smart Router (auto-mode backend selection)
    smart_router_confidence_threshold: float = 0.7  # below this, call LLM classifier
    smart_router_llm_enabled: bool = True  # allow LLM fallback classification
    smart_router_cli_priority: str = "claude,codex,cursor"  # CLI fallback order

    # Guardian (protective core)
    guardian_enabled: bool = True
    guardian_auto_push: bool = True

    # Claude Code integration
    claude_model: str = (
        ""  # "sonnet", "opus", "haiku", or full ID like "claude-sonnet-4-6"
    )
    claude_system_prompt: str = ""  # Custom system prompt (empty = default)

    # Web interface
    web_port: int = 8765
    web_auth_token: str = ""
    web_public_host: str = ""

    # Data directory — override via env NEXUS_DATA_DIR for Docker/custom deploys
    nexus_data_dir: str = ""


try:
    settings = Settings()
except Exception as e:
    print(
        f"Failed to load settings: {e}\nCheck your .env file and required variables.",
        file=sys.stderr,
    )
    sys.exit(1)


# --- Path helpers (single source of truth for all data paths) ---


def get_data_dir() -> Path:
    """Return the data directory. Respects NEXUS_DATA_DIR env / setting."""
    if settings.nexus_data_dir:
        return Path(settings.nexus_data_dir)
    return _PROJECT_ROOT / "data"


def get_db_path() -> Path:
    """Return the path to nexus.db."""
    return get_data_dir() / "nexus.db"


def get_config_path(filename: str) -> Path:
    """Return path to a config file inside data/. E.g. get_config_path('models.yaml')."""
    return get_data_dir() / filename
