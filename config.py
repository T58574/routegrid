import sys
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional

class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    telegram_bot_token: str
    telegram_user_id: int
    groq_api_key: str
    gemini_api_key: str = ""
    cerebras_api_key: str = ""
    openrouter_api_key: str = ""
    sambanova_api_key: str = ""
    cloudflare_account_id: str = ""
    cloudflare_api_token: str = ""
    mistral_api_key: str = ""
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = ""
    tts_provider: str = "edge"              # "edge", "elevenlabs", "auto"
    tts_voice_ru: str = "ru-RU-SvetlanaNeural"
    tts_voice_en: str = "en-US-EmmaMultilingualNeural"
    tts_rate: str = "+20%"
    voice_responses: bool = False

    # STT
    stt_provider: str = "groq"             # "groq" or "speechmatics"
    speechmatics_api_key: str = ""

    # Supabase (cloud storage)
    supabase_url: str = ""
    supabase_key: str = ""
    storage_backend: str = "auto"       # "supabase", "sqlite", "auto"

    # Context management
    context_max_messages: int = 30      # before summarization triggers
    summary_batch_size: int = 20        # how many messages to summarize at once

    # Briefing
    default_city: str = "Ekaterinburg"   # city for weather in startup briefing
    briefing_enabled: bool = True

    # Symbiont monitors
    monitor_system_interval: int = 30   # minutes
    monitor_crypto_interval: int = 15
    monitor_news_interval: int = 60
    crypto_alert_threshold: float = 5.0  # % change

    # Content feeds
    nasa_api_key: str = ""
    reddit_subreddits: str = "programming,technology,pathofexile,MachineLearning,selfhosted"
    hn_keywords: str = "LLM,AI,GPT,Claude,Machine Learning,Neural"
    arxiv_categories: str = "cs.AI,cs.CL"
    mood_check_time: str = "21:00"

    # Sub-agents (parallel execution)
    subagent_max_concurrent: int = 3
    subagent_max_rounds: int = 5
    subagent_timeout: int = 120
    subagent_enabled: bool = True

    # Guardian (protective core)
    guardian_enabled: bool = True
    guardian_auto_push: bool = True

    # Web interface
    web_port: int = 8765
    web_auth_token: str = ""

try:
    settings = Settings()
except Exception as e:
    print(f"Failed to load settings: {e}\nCheck your .env file and required variables.", file=sys.stderr)
    sys.exit(1)
