import sys
from pathlib import Path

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

    # Briefing
    default_city: str = "Ekaterinburg"  # city for weather in startup briefing
    briefing_enabled: bool = True

    # Symbiont monitors
    monitor_system_interval: int = 30  # minutes
    monitor_crypto_interval: int = 15
    monitor_news_interval: int = 60
    crypto_alert_threshold: float = 5.0  # % change

    # Content feeds
    nasa_api_key: str = ""
    reddit_subreddits: str = (
        "programming,technology,pathofexile,MachineLearning,selfhosted"
    )
    hn_keywords: str = "LLM,AI,GPT,Claude,Machine Learning,Neural"
    arxiv_categories: str = "cs.AI,cs.CL"
    mood_check_time: str = "21:00"

    # Sub-agents (parallel execution)
    subagent_max_concurrent: int = 3
    subagent_max_rounds: int = 5
    subagent_timeout: int = 120
    subagent_enabled: bool = True

    # Memory & Soul
    memory_extraction_enabled: bool = True
    core_memory_max_tokens: int = 800
    soul_enabled: bool = True
    soul_reflection_time: str = "23:00"
    soul_mood_adaptation: bool = True

    # Auto-decomposition (multi-agent orchestrator)
    auto_decompose_enabled: bool = True
    auto_decompose_max_agents: int = 4
    auto_decompose_simple_threshold: int = 3  # complexity score <= this = single agent
    auto_decompose_prefer_light_models: bool = True
    auto_decompose_ask_questions: bool = True
    auto_decompose_max_rounds: int = 3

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
