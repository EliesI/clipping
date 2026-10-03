from pathlib import Path

from clipfactory.settings import Settings, get_settings


def test_settings_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("CF_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CF_BRAIN_BACKEND", "anthropic_api")
    s = Settings()
    assert s.data_dir == tmp_path
    assert s.brain_backend == "anthropic_api"


def test_defaults():
    s = Settings(_env_file=None)
    assert s.whisper_model == "large-v3"
    assert s.encoder == "x264"
    assert s.source_retention_days == 30 and s.clip_retention_days == 90 and s.debug_videos is False
    assert s.lease_seconds == 600
    assert s.config_dir == Path("/app/config")
    assert s.stripe_secret_key == "" and s.stripe_webhook_secret == "" and s.stripe_test_clock == ""
    assert s.site_url == "http://localhost:3010" and s.gpu_eur_per_hour == 0.64


def test_get_settings_is_cached():
    get_settings.cache_clear()
    assert get_settings() is get_settings()


def test_env_file_is_configurable(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("CF_BRAIN_MAX_CALLS_PER_HOUR", raising=False)
    (tmp_path / ".env").write_text("CF_BRAIN_MAX_CALLS_PER_HOUR=0\n")
    monkeypatch.setenv("CF_ENV_FILE", "")          # tests : jamais de .env de production
    assert Settings().brain_max_calls_per_hour == 30
    monkeypatch.setenv("CF_ENV_FILE", str(tmp_path / ".env"))
    assert Settings().brain_max_calls_per_hour == 0


def test_account_settings_defaults(monkeypatch):
    from clipfactory.settings import Settings
    monkeypatch.delenv("CF_ADMIN_TOKEN", raising=False)
    s = Settings(_env_file=None)
    assert s.admin_token == "" and s.cookie_secure is False
    assert s.origins == {"http://localhost:3010", "http://127.0.0.1:3010", "http://web:3000"}


def test_origins_parsing(monkeypatch):
    from clipfactory.settings import Settings
    monkeypatch.setenv("CF_ALLOWED_ORIGINS", " https://a.fr , https://b.fr ,")
    assert Settings(_env_file=None).origins == {"https://a.fr", "https://b.fr"}


def test_env_example_documents_site_settings():
    lines = (Path(__file__).parent.parent / ".env.example").read_text(encoding="utf-8").splitlines()
    values = dict(line.split("=", 1) for line in lines if line.startswith("CF_"))
    defaults = Settings(_env_file=None)
    assert values["CF_ALLOWED_ORIGINS"] == defaults.allowed_origins
    assert values["CF_COOKIE_SECURE"] == "false" and defaults.cookie_secure is False


import pytest

from clipfactory.settings import MissingProductionSettings

PROD = {
    "CF_ENV": "prod",
    "CF_ADMIN_TOKEN": "a" * 40,
    "CF_STRIPE_SECRET_KEY": "sk_test_SECRETVALUE1",
    "CF_STRIPE_WEBHOOK_SECRET": "whsec_SECRETVALUE2",
    "CF_BREVO_API_KEY": "xkeysib-SECRETVALUE3",
    "CF_ADMIN_EMAIL": "admin@clipy.fr",
    "CF_SITE_URL": "https://clipy.fr",
    "CF_ALLOWED_ORIGINS": "https://clipy.fr",
    "CF_S3_ENDPOINT": "https://compte.eu.r2.cloudflarestorage.com",
    "CF_S3_PUBLIC_ENDPOINT": "https://compte.eu.r2.cloudflarestorage.com",
    "CF_S3_ACCESS_KEY_ID": "r2-id",
    "CF_S3_SECRET_ACCESS_KEY": "SECRETVALUE4",
    "CF_BACKUP_ACCESS_KEY_ID": "r2-backup-id",
    "CF_BACKUP_SECRET_ACCESS_KEY": "SECRETVALUE5",
    "CF_BRAIN_BACKEND": "anthropic_api",
    "ANTHROPIC_API_KEY": "sk-ant-SECRETVALUE6",
}


@pytest.fixture
def prod_env(monkeypatch):
    for k, v in PROD.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setenv("CF_ENV_FILE", "")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_env_defaults_and_secure_cookie(monkeypatch):
    for k in ("CF_ENV", "CF_COOKIE_SECURE"):
        monkeypatch.delenv(k, raising=False)
    s = Settings(_env_file=None)
    assert s.env == "local" and s.secure_cookie is False and s.production_problems() == []
    assert (s.backup_bucket, s.backup_retention_days, s.backup_hour) == ("clipy-backups", 30, 3)
    assert (s.mail_from, s.mail_from_name, s.brevo_api_key, s.admin_email) == ("no-reply@clipy.fr", "Clipy", "", "")
    assert Settings(_env_file=None, cookie_secure=True).secure_cookie is True


def test_prod_with_every_secret_starts(prod_env):
    s = get_settings()
    assert s.env == "prod" and s.secure_cookie is True and s.production_problems() == []


@pytest.mark.parametrize("missing, named", [
    ("CF_ADMIN_TOKEN", "CF_ADMIN_TOKEN"),
    ("CF_STRIPE_SECRET_KEY", "CF_STRIPE_SECRET_KEY"),
    ("CF_STRIPE_WEBHOOK_SECRET", "CF_STRIPE_WEBHOOK_SECRET"),
    ("CF_BREVO_API_KEY", "CF_BREVO_API_KEY"),
    ("CF_ADMIN_EMAIL", "CF_ADMIN_EMAIL"),
    ("CF_SITE_URL", "CF_SITE_URL"),
    ("CF_S3_ACCESS_KEY_ID", "CF_S3_ACCESS_KEY_ID"),
    ("CF_S3_PUBLIC_ENDPOINT", "CF_S3_PUBLIC_ENDPOINT"),
    ("CF_BACKUP_SECRET_ACCESS_KEY", "CF_BACKUP_SECRET_ACCESS_KEY"),
    ("ANTHROPIC_API_KEY", "ANTHROPIC_API_KEY"),
])
def test_prod_refuses_missing_secrets_without_leaking_values(prod_env, monkeypatch, missing, named):
    monkeypatch.delenv(missing)
    get_settings.cache_clear()
    with pytest.raises(MissingProductionSettings) as e:
        get_settings()
    message = str(e.value)
    assert named in message
    assert "SECRETVALUE" not in message and "a" * 40 not in message   # noms seulement, jamais les valeurs


def test_prod_site_url_must_be_an_allowed_origin(prod_env, monkeypatch):
    monkeypatch.setenv("CF_ALLOWED_ORIGINS", "https://autre.fr")
    get_settings.cache_clear()
    with pytest.raises(MissingProductionSettings, match="CF_ALLOWED_ORIGINS"):
        get_settings()


def test_api_refuses_to_start_in_prod_without_secrets(monkeypatch):
    from fastapi.testclient import TestClient

    from clipfactory.api.app import app
    monkeypatch.setenv("CF_ENV", "prod")
    monkeypatch.setenv("CF_ENV_FILE", "")
    get_settings.cache_clear()
    try:
        with pytest.raises(MissingProductionSettings):
            with TestClient(app):
                pass
    finally:
        get_settings.cache_clear()
