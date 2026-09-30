"""Réglages de l'usine, lus dans l'environnement (préfixe CF_) et dans .env."""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CF_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://clip:clip@db:5432/clip"
    data_dir: Path = Path("/app/data")
    config_dir: Path = Path("/app/config")
    prompts_dir: Path = Path("/app/prompts")
    api_url: str = "http://localhost:8000"

    brain_backend: Literal["claude_code", "anthropic_api"] = "claude_code"
    brain_model: str = "claude-opus-5-5"
    brain_max_calls_per_hour: int = 30
    brain_timeout_s: int = 900

    whisper_model: str = "large-v3"
    encoder: Literal["x264", "nvenc"] = "x264"
    retention_days: int = 30
    lease_seconds: int = 600
    io_concurrency: int = 4
    poll_interval_s: float = 2.0


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
