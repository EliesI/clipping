"""Réglages de l'usine, lus dans l'environnement (préfixe CF_) et dans .env."""
import os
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
    assets_dir: Path = Path("/app/assets")
    api_url: str = "http://localhost:8000"

    # comptes : jeton de la ligne de commande (vide = routes d'administration fermées), cookie Secure en production,
    # origines autorisées pour les requêtes qui modifient des données avec une session
    admin_token: str = ""
    cookie_secure: bool = False
    allowed_origins: str = "http://localhost:3010,http://127.0.0.1:3010,http://web:3000"

    brain_backend: Literal["claude_code", "anthropic_api"] = "claude_code"
    brain_model: str = "claude-opus-5-5"
    brain_max_calls_per_hour: int = 30
    brain_timeout_s: int = 900

    whisper_model: str = "large-v3"
    encoder: Literal["x264", "nvenc"] = "x264"
    debug_videos: bool = True    # debug-<modèle>.mp4 dans le dossier du clip (cadrage annoté + rendu)
    retention_days: int = 30
    lease_seconds: int = 600
    io_concurrency: int = 4
    poll_interval_s: float = 2.0

    def __init__(self, **values):
        # CF_ENV_FILE choisit le fichier d'environnement (vide = aucun) : les tests ignorent le .env de production
        values.setdefault("_env_file", os.environ.get("CF_ENV_FILE", ".env") or None)
        super().__init__(**values)

    @property
    def origins(self) -> set[str]:
        return {o.strip() for o in self.allowed_origins.split(",") if o.strip()}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
