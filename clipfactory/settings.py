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

    # stockage objet : MinIO de Compose par défaut ; R2 staging : valeurs dans .env.staging (voir README)
    s3_endpoint: str = "http://minio:9000"
    s3_public_endpoint: str = "http://localhost:9000"   # adresse des liens signés, vue par le navigateur
    s3_bucket: str = "clipy-dev"
    s3_region: str = "us-east-1"                        # MinIO l'accepte sans réglage ; R2 : auto
    s3_access_key_id: str = "clipy"                     # identifiants MinIO de développement (non secrets)
    s3_secret_access_key: str = "clipy-dev-secret"
    signed_url_ttl_s: int = 14400   # 4 h : le lecteur redemande des morceaux à l'adresse signée tant que la page vit
    work_dir: Path = Path("/tmp/clipfactory/work")      # dossiers de travail des tâches (supprimés à la fin)
    cache_dir: Path = Path("/tmp/clipfactory/cache")    # gros fichiers téléchargés, réutilisés entre tâches
    cache_max_gb: float = 20
    min_free_gb: float = 5          # en dessous, une tâche est reportée
    product_slug: str = "clipy"     # nom des fichiers téléchargés : clipy-clip-<id>.mp4

    # paiement Stripe (mode test en local) : clés dans .env, remplies par l'utilisateur ; vides dans les tests
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_test_clock: str = ""               # essais manuels seulement : horloge de test Stripe des nouveaux clients
    site_url: str = "http://localhost:3010"   # adresse publique du site : retours de Checkout et du portail Stripe
    gpu_eur_per_hour: float = 0.64            # coût GPU estimé (≈ L4 RunPod), remplacé par le coût réel en D2

    brain_backend: Literal["claude_code", "anthropic_api"] = "claude_code"
    brain_model: str = "claude-opus-5-5"
    brain_max_calls_per_hour: int = 30
    brain_timeout_s: int = 900

    whisper_model: str = "large-v3"
    encoder: Literal["x264", "nvenc"] = "x264"
    debug_videos: bool = False   # debug-<modèle>.mp4 (cadrage annoté + rendu) envoyé dans le stockage avec le rendu
    source_retention_days: int = 30   # source, transcription et orateurs d'une vidéo
    clip_retention_days: int = 90     # fichiers d'un clip, comptés depuis son dernier rendu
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
