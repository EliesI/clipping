"""Réglages de l'usine, lus dans l'environnement (préfixe CF_) et dans .env."""
import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CF_", env_file=".env", extra="ignore", populate_by_name=True)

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
    # connexion avec Google (OAuth) : identifiant client du projet Google Cloud ; vides = bouton masqué et routes 404.
    # Adresse de retour à déclarer chez Google : {site_url}/backend/auth/google/callback
    google_client_id: str = ""
    google_client_secret: str = ""
    # publication sur TikTok (app « Clipy SaaS », Login Kit + Content Posting API) : vides = fonction absente.
    # Adresse de retour à déclarer chez TikTok : {site_url}/backend/tiktok/callback
    tiktok_client_key: str = Field("", validation_alias=AliasChoices("CF_TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_KEY"))
    tiktok_client_secret: str = Field("", validation_alias=AliasChoices("CF_TIKTOK_CLIENT_SECRET",
                                                                       "TIKTOK_CLIENT_SECRET"))
    tiktok_audited: bool = False      # app auditée par TikTok ; sinon publications directes en « Moi uniquement »
    token_key: str = ""               # clé Fernet des jetons des réseaux sociaux (clipfactory/secretbox.py)
    twitch_client_id: str = ""        # application Twitch (dev.twitch.tv) : clips des spectateurs d'une rediff
    twitch_client_secret: str = ""
    elevenlabs_key: str = ""          # Scribe (ElevenLabs) pour les sous-titres ; vide : Whisper
    # YouTube bloque l'IP du VPS : aperçu via l'API YouTube Data v3 (clé vide = yt-dlp), téléchargement sur le PC
    youtube_api_key: str = ""
    youtube_ingest_on_gpu: bool = False
    # YouTube sans le PC (youtube_auth.py) : cookies d'un compte Google dédié (cookies.txt en base64) et proxy
    # (http://utilisateur:mot_de_passe@hôte:port) ; cookies vides = YouTube reste sur le PC
    youtube_cookies_b64: str = ""
    youtube_proxy: str = ""
    # liens YouTube des clients (CF_YOUTUBE_PUBLIC) : refusés tant que rien ne peut les télécharger (plus de proxy) ;
    # l'agent garde YouTube (liste et API depuis le VPS, téléchargement sur le PC)
    youtube_public: bool = False
    youtube_check_interval_s: int = 6 * 3600  # essai régulier depuis le worker-io (alerte si YouTube bloque)
    # rediffs Twitch réservées aux abonnés, pour l'agent seulement (twitch_auth.py) : cookies.txt en base64
    twitch_cookies_b64: str = ""
    # calcul GPU (spec D2) : mode initial, puis `clip gpu mode` (stocké en base) ; vide = runpod en prod, local ailleurs
    gpu_mode: Literal["runpod", "local", "hybride"] | None = None
    runpod_api_key: str = ""                  # VPS seulement : répartiteur et `clip runpod check`
    runpod_endpoint_id: str = ""
    runpod_api_url: str = "https://api.runpod.ai/v2"
    runpod_rest_url: str = "https://api.runpod.io/v2"
    runpod_max_inflight: int = 3              # tâches envoyées à RunPod en même temps, au plus
    runpod_execution_timeout_s: int = 1800    # 30 min par tâche
    runpod_eur_per_second: float = 0.000165   # L4 ≈ 0,69 $/h × 0,86 ; coût = executionTime RunPod × ce tarif
    local_gpu_eur_per_hour: float = 0.0       # PC de l'utilisateur : électricité, comptée nulle par défaut
    dispatch_interval_s: float = 5.0          # un tour du répartiteur RunPod
    # jetons des workers distants, côté serveur : un par type de machine ; vides = /workers/* fermé
    worker_token_local: str = ""
    worker_token_runpod: str = ""
    remote_lease_s: int = 120                 # bail d'une tâche d'un worker distant (signe de vie toutes les 20 s)
    # worker GPU distant (PC, RunPod) : aucune base ; API par CF_API_URL et jeton CF_WORKER_TOKEN, fichiers par R2
    worker_remote: bool = False
    worker_token: str = ""
    worker_agent_only: bool = False           # le PC ne prend que les tâches de l'agent (CF_WORKER_AGENT_ONLY=1)
    worker_name: str = ""                     # nom affiché par `clip gpu status` (défaut : nom de la machine)
    models_dir: Path | None = None            # modèles de détection ; défaut data_dir/models (RunPod : volume réseau)

    # environnement (spec D4 §2) : local (PC), staging (plus tard), prod (VPS). En prod : cookie Secure, e-mails par
    # Resend (ou Brevo), démarrage refusé si un réglage requis manque (production_problems)
    env: Literal["local", "staging", "prod"] = "local"
    resend_api_key: str = ""                 # API Resend (prod) ; ailleurs, e-mails dans les journaux
    brevo_api_key: str = ""                  # ancien service, utilisé seulement sans clé Resend
    mail_from: str = "no-reply@clipy.fr"
    mail_from_name: str = "Clipy"
    admin_email: str = ""                    # alertes : tâches en échec, webhook Stripe, sauvegarde échouée
    # alertes aussi sur Telegram : jeton du bot (@BotFather) et identifiant de la discussion ; vides = e-mail seul
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""
    # sauvegardes de la base : bucket à part, clé dédiée (vides en local : identifiants du stockage principal)
    backup_bucket: str = "clipy-backups"
    backup_access_key_id: str = ""
    backup_secret_access_key: str = ""
    backup_retention_days: int = 30
    backup_hour: int = 3                     # heure de Paris de la sauvegarde nocturne

    brain_backend: Literal["claude_code", "anthropic_api"] = "claude_code"
    brain_model: str = "claude-opus-5-5"
    # par étape (propose : recherche des moments, select : bornes d'un passage, metadata : titres) : modèle (vide :
    # brain_model) et effort de réflexion de l'API (low, medium, high… ; vide : défaut du modèle, medium sur Opus 5.5)
    brain_model_metadata: str = ""
    brain_model_caption: str = "claude-sonnet-5-5"   # description TikTok d'un clip, à la demande (bouton du site)
    brain_effort_propose: str = ""
    brain_effort_select: str = ""
    brain_effort_metadata: str = ""
    brain_effort_caption: str = ""
    # recherche des moments : horodatages arrondis à la seconde (≈ 10 % de jetons en moins ; même qualité mesurée le
    # 2026-10-12 sur le banc Twitch et sur le GPU de staging)
    propose_compact_transcript: bool = True
    brain_max_calls_per_hour: int = 30
    # titres, légendes et hashtags par plateforme écrits par le cerveau (étape metadata) : coupés pour l'instant
    metadata_enabled: bool = False
    brain_timeout_s: int = 900

    whisper_model: str = "large-v3"
    encoder: Literal["x264", "nvenc"] = "x264"
    debug_videos: bool = False   # debug-<modèle>.mp4 (cadrage annoté + rendu) envoyé dans le stockage avec le rendu
    source_retention_days: int = 30   # source, transcription et orateurs d'une vidéo
    clip_retention_days: int = 90     # fichiers d'un clip, comptés depuis son dernier rendu
    # vidéos de l'agent : fichiers d'un clip jamais publié supprimés après ce délai (compté depuis son dernier rendu)
    unpublished_clip_retention_days: int = 30
    storage_alert_gb: float = 100     # alerte quotidienne à l'administrateur au-delà de cette taille du stockage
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

    @property
    def google_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def tiktok_enabled(self) -> bool:
        return bool(self.tiktok_client_key and self.tiktok_client_secret and self.token_key)

    @property
    def secure_cookie(self) -> bool:
        """Cookie de session réservé au HTTPS : toujours en prod, ailleurs selon CF_COOKIE_SECURE."""
        return self.cookie_secure or self.env == "prod"

    @property
    def initial_gpu_mode(self) -> str:
        """Mode GPU tant que `clip gpu mode` n'a rien enregistré en base."""
        return self.gpu_mode or ("runpod" if self.env == "prod" else "local")

    @property
    def models_path(self) -> Path:
        return self.models_dir or self.data_dir / "models"

    def production_problems(self) -> list[str]:
        """Réglages requis en prod absents ou invalides : noms seulement, jamais les valeurs (elles finiraient dans
        les journaux). Vide hors prod."""
        if self.env != "prod":
            return []
        bad: list[str] = []
        if len(self.admin_token) < 32:
            bad.append("CF_ADMIN_TOKEN (32 caractères minimum)")
        if not self.stripe_secret_key.startswith(("sk_live_", "sk_test_", "rk_live_", "rk_test_")):
            bad.append("CF_STRIPE_SECRET_KEY")
        if not self.stripe_webhook_secret.startswith("whsec_"):
            bad.append("CF_STRIPE_WEBHOOK_SECRET")
        if not (self.resend_api_key or self.brevo_api_key):
            bad.append("CF_RESEND_API_KEY (ou CF_BREVO_API_KEY)")
        if "@" not in self.admin_email:
            bad.append("CF_ADMIN_EMAIL")
        site = self.site_url.rstrip("/")
        if not site.startswith("https://"):
            bad.append("CF_SITE_URL (https://…)")
        elif site not in self.origins:
            bad.append("CF_ALLOWED_ORIGINS (doit contenir CF_SITE_URL)")
        if (not self.s3_endpoint.startswith("https://") or self.s3_access_key_id in ("", "clipy")
                or self.s3_secret_access_key in ("", "clipy-dev-secret")):
            bad.append("CF_S3_ENDPOINT / CF_S3_ACCESS_KEY_ID / CF_S3_SECRET_ACCESS_KEY (clé R2 de clipy-prod)")
        if not self.s3_public_endpoint.startswith("https://"):
            bad.append("CF_S3_PUBLIC_ENDPOINT (https://…)")
        if not (self.backup_access_key_id and self.backup_secret_access_key):
            bad.append("CF_BACKUP_ACCESS_KEY_ID / CF_BACKUP_SECRET_ACCESS_KEY (clé R2 de clipy-backups)")
        # l'abonnement Claude (claude_code) est réservé à l'usage personnel : en prod, l'API Anthropic
        if self.brain_backend != "anthropic_api" or not os.environ.get("ANTHROPIC_API_KEY"):
            bad.append("CF_BRAIN_BACKEND=anthropic_api et ANTHROPIC_API_KEY")
        mode = self.initial_gpu_mode
        if mode in ("runpod", "hybride"):
            if not self.runpod_api_key:
                bad.append("CF_RUNPOD_API_KEY (calcul GPU sur RunPod)")
            if not self.runpod_endpoint_id:
                bad.append("CF_RUNPOD_ENDPOINT_ID (calcul GPU sur RunPod)")
        if (mode in ("local", "hybride") or self.worker_token_local) and len(self.worker_token_local) < 32:
            bad.append("CF_WORKER_TOKEN_LOCAL (32 caractères minimum : worker GPU du PC)")
        if self.worker_token_runpod and len(self.worker_token_runpod) < 32:
            bad.append("CF_WORKER_TOKEN_RUNPOD (32 caractères minimum)")
        return bad


class MissingProductionSettings(RuntimeError):
    """CF_ENV=prod sans un réglage requis : le service refuse de démarrer (le message ne contient que des noms)."""

    def __init__(self, problems: list[str]):
        super().__init__("CF_ENV=prod : réglages manquants ou invalides (voir .env.prod.example) : "
                         + ", ".join(problems))
        self.problems = problems


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    problems = settings.production_problems()
    if problems:
        raise MissingProductionSettings(problems)
    return settings
