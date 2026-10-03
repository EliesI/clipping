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
