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
    # Gnani Evon through its OpenAI-compatible server; used when LLM_* are not set.
    evon_base_url: str = ""
    evon_api_key: str = ""
    evon_model: str = "gnani/gnani-evon-v3.3-30B-A3B"
    stt_provider: str = "gnani"      # gnani | fake
    tts_provider: str = "gnani"      # gnani | fake
    admin_password: str = ""         # empty = recruiter side open (local dev)
    allowed_origins: str = "*"
    public_app_url: str = "http://localhost:3000"
    # Interview behaviour
    endpoint_silence_ms: int = 800
    nudge_after_s: float = 14.0
    llm_background_slots: int = 1     # model calls nobody is waiting on (scoring, fairness rewrites) never take more than this many slots
    assess_timeout_s: float = 9.0     # past this, the turn runs on the plan's own words rather than keep the candidate waiting
    eval_samples: int = 3
    audio_retention_days: int = 90      # voice recordings are deleted after this; transcripts and scores stay for the hiring record
    max_utterance_s: float = 50.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
