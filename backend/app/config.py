from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    database_url: str = "sqlite+aiosqlite:///./cadence.db"
    gnani_api_key: str = ""
    # Any OpenAI-compatible chat endpoint (Gnani Evon, Groq, OpenRouter, OpenAI ...).
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_provider: str = "auto"       # auto | openai | fake
    stt_provider: str = "gnani"      # gnani | fake
    tts_provider: str = "gnani"      # gnani | fake
    admin_password: str = ""         # empty = recruiter side open (local dev)
    allowed_origins: str = "*"
    public_app_url: str = "http://localhost:3000"
    # Interview behaviour
    endpoint_silence_ms: int = 800
    nudge_after_s: float = 14.0
    max_utterance_s: float = 50.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
