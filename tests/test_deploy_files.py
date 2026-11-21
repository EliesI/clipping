"""Fichiers de déploiement : services, ports, images, secrets attendus (la validation par Docker et Caddy est faite
par scripts/check-deploy.sh, en CI et avant chaque fusion)."""
import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not (ROOT / "compose.prod.yaml").exists(), reason="fichiers absents de l'image")


def compose() -> dict:
    return yaml.safe_load((ROOT / "compose.prod.yaml").read_text(encoding="utf-8"))


def test_services_ports_and_images():
    services = compose()["services"]
    assert set(services) == {"caddy", "db", "api", "web", "worker-io", "backup", "migrate", "umami"}
    for name, svc in services.items():
        if name == "caddy":
            assert svc["ports"] == ["80:80", "443:443", "443:443/udp"]
        else:
            assert "ports" not in svc, f"{name} ne doit publier aucun port"
    for name in ("api", "worker-io", "backup", "migrate"):
        assert re.search(r"clipy-api:\$\{CLIPY_TAG", services[name]["image"]), name
        assert services[name]["environment"]["CF_ENV"] == "prod"
        assert services[name]["env_file"] == [".env.prod"]
    assert re.search(r"clipy-web:\$\{CLIPY_TAG", services["web"]["image"])
    assert services["web"]["environment"]["CF_ENV"] == "prod"
    assert services["migrate"]["profiles"] == ["tools"] and services["migrate"]["command"] == "alembic upgrade head"
    text = (ROOT / "compose.prod.yaml").read_text(encoding="utf-8")
    assert "minio" not in text and "worker-gpu" not in text and "rustfs" not in text


def test_env_prod_example_lists_every_required_setting_without_values():
    lines = (ROOT / ".env.prod.example").read_text(encoding="utf-8").splitlines()
    values = dict(l.split("=", 1) for l in lines if l and not l.startswith("#"))
    for name in ("CF_ADMIN_TOKEN", "CF_STRIPE_SECRET_KEY", "CF_STRIPE_WEBHOOK_SECRET", "CF_RESEND_API_KEY",
                 "CF_ADMIN_EMAIL", "CF_SITE_URL", "CF_ALLOWED_ORIGINS", "CF_S3_ENDPOINT", "CF_S3_PUBLIC_ENDPOINT",
                 "CF_S3_ACCESS_KEY_ID", "CF_S3_SECRET_ACCESS_KEY", "CF_S3_BUCKET", "CF_BACKUP_ACCESS_KEY_ID",
                 "CF_BACKUP_SECRET_ACCESS_KEY", "CF_BACKUP_BUCKET", "CF_BRAIN_BACKEND", "ANTHROPIC_API_KEY",
                 "CF_DATABASE_URL", "POSTGRES_PASSWORD", "CLIPY_DOMAIN", "ACME_EMAIL"):
        assert name in values, name
    secrets = ("CF_ADMIN_TOKEN", "CF_STRIPE_SECRET_KEY", "CF_STRIPE_WEBHOOK_SECRET", "CF_RESEND_API_KEY",
               "CF_S3_SECRET_ACCESS_KEY", "CF_BACKUP_SECRET_ACCESS_KEY", "ANTHROPIC_API_KEY", "POSTGRES_PASSWORD")
    assert all(values[s] == "" for s in secrets)
    assert values["CF_S3_BUCKET"] == "clipy-prod" and values["CF_BACKUP_BUCKET"] == "clipy-backups"
    assert values["CF_SITE_URL"] == values["CF_ALLOWED_ORIGINS"] == "https://www.clipy.fr"


def test_caddyfile_headers_redirect_and_webhook():
    text = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    for header in ("Strict-Transport-Security", "X-Content-Type-Options", "Referrer-Policy", "Permissions-Policy"):
        assert header in text
    assert "www.{$CLIPY_DOMAIN}" in text and "redir https://www.{$CLIPY_DOMAIN}{uri} permanent" in text
    assert "reverse_proxy web:3000" in text and "handle /backend/billing/webhook" in text
    assert "handle /backend/admin*" in text and "handle /backend/tasks*" in text   # routes de la ligne de commande
    assert "trusted_proxies" not in text        # jamais d'X-Forwarded-For client accepté
    assert "Cross-Origin" not in text           # COOP/COEP de l'éditeur : posés par Next, inchangés


def test_secrets_never_tracked():
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".env.prod" in ignored and "\n.env.gpu\n" in ignored and ".env.gpu-prod" not in ignored
    docker_ignored = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    assert ".env.*" in docker_ignored and "web/node_modules" in docker_ignored


def test_caddy_and_db_get_only_their_own_variables():
    services = compose()["services"]
    for name, keys in (("caddy", {"CLIPY_DOMAIN", "ACME_EMAIL", "CSP_STORAGE"}),
                       ("db", {"POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB"})):
        assert "env_file" not in services[name] and set(services[name]["environment"]) == keys


def test_caddy_access_log_drops_the_token_parameter():
    text = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    assert re.search(r"format filter \{\s*request>uri query \{\s*delete jeton", text)


def test_images_workflow_publishes_latest_only_from_main():
    text = (ROOT / ".github" / "workflows" / "images.yml").read_text(encoding="utf-8")
    assert "github.ref == 'refs/heads/main'" in text and ":latest" in text
    assert not re.search(r"^\s+ghcr\.io/.*:latest\s*$", text, re.M)


def test_caddy_sends_the_workers_api_straight_to_the_api():
    text = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    site = text.split("www.{$CLIPY_DOMAIN} {", 1)[1]            # le site canonique (le domaine nu redirige en 308)
    full = site.split("handle /backend/workers/*", 1)[1].split("\n\t}", 1)[0]
    assert re.search(r"request_body\s*\{\s*max_size 10MB", full)           # corps limités (exposé à Internet)
    block = full.split("}", 1)[1]
    assert "uri strip_prefix /backend" in block and "reverse_proxy api:8000" in block
    assert site.index("handle /backend/billing/webhook") < site.index("handle /backend/workers/*")
    assert site.index("handle /backend/workers/*") < site.index("reverse_proxy web:3000")


def test_gpu_worker_of_the_pc_has_no_database():
    gpu = yaml.safe_load((ROOT / "compose.gpu.yaml").read_text(encoding="utf-8"))
    assert set(gpu["services"]) == {"gpu-base", "worker-gpu"}
    svc = gpu["services"]["worker-gpu"]
    assert svc["env_file"] == [".env.gpu"] and svc["environment"]["CF_WORKER_REMOTE"] == "1"
    assert svc["command"] == "python -m clipfactory.workers.run gpu" and "ports" not in svc
    assert gpu["services"]["gpu-base"]["build"]["dockerfile"] == "docker/gpu.prod.Dockerfile"
    assert svc["build"]["dockerfile"] == "docker/gpu.agent.Dockerfile"
    assert svc["environment"]["CF_WORKER_AGENT_ONLY"] == "1" and svc["environment"]["CF_BRAIN_BACKEND"] == "claude_code"
    assert svc["environment"]["ANTHROPIC_API_KEY"] == ""
    assert "${HOME}/.claude:/root/.claude" in svc["volumes"] and "${HOME}/.claude.json:/root/.claude.json" in svc["volumes"]
    assert "gpu-work:/tmp/clipfactory" in svc["volumes"]          # travail et cache des moments gardés
    lines = (ROOT / ".env.gpu.example").read_text(encoding="utf-8").splitlines()
    values = dict(l.split("=", 1) for l in lines if l and not l.startswith("#"))
    assert not any(k.startswith(("CF_DATABASE", "POSTGRES")) for k in values)
    # adresse canonique www. : le domaine nu répond par une redirection 308 que httpx ne suit pas
    assert values["CF_WORKER_REMOTE"] == "1" and values["CF_API_URL"] == "https://www.clipy.fr/backend"
    assert values["CF_WORKER_TOKEN"] == "" and values["CF_S3_SECRET_ACCESS_KEY"] == ""
    assert values["CF_S3_BUCKET"] == "clipy-prod" and values["CF_BRAIN_BACKEND"] == "anthropic_api"
    for key in ("CF_ELEVENLABS_KEY", "CF_TWITCH_CLIENT_ID", "CF_TWITCH_CLIENT_SECRET", "ANTHROPIC_API_KEY",
                "CF_BRAIN_MODEL", "CF_WHISPER_MODEL", "CF_MODELS_DIR", "CF_CACHE_DIR", "CF_WORKER_NAME"):
        assert key in values, key


def test_gpu_image_is_the_runpod_worker():
    text = (ROOT / "docker" / "gpu.prod.Dockerfile").read_text(encoding="utf-8")
    assert '".[gpu,runpod]"' in text and "COPY config ./config" in text
    assert "COPY prompts ./prompts" in text and "deno.land/install.sh" in text and "unzip" in text
    assert 'CMD ["python", "-m", "clipfactory.workers.runpod_handler"]' in text
    assert "CF_DATABASE_URL" not in text and ".env" not in text.replace('CF_ENV_FILE=""', "")
    images = (ROOT / ".github" / "workflows" / "images.yml").read_text(encoding="utf-8")
    assert "docker/gpu.prod.Dockerfile" in images and "clipy-gpu" in images
    gpu = yaml.safe_load(images)["jobs"]["gpu"]
    tags = next(s["with"]["tags"] for s in gpu["steps"] if s.get("uses", "").startswith("docker/build-push"))
    assert "github.ref == 'refs/heads/main'" in tags                 # latest seulement sur main


def test_env_prod_example_lists_gpu_settings():
    lines = (ROOT / ".env.prod.example").read_text(encoding="utf-8").splitlines()
    values = dict(l.split("=", 1) for l in lines if l and not l.startswith("#"))
    assert values["CF_GPU_MODE"] == "runpod" and values["CF_RUNPOD_MAX_INFLIGHT"] == "8"
    assert values["CF_RUNPOD_API_KEY"] == values["CF_RUNPOD_ENDPOINT_ID"] == values["CF_WORKER_TOKEN_LOCAL"] == ""
    assert values["CF_RUNPOD_EUR_PER_SECOND"] == "0.000165"


def test_requests_wait_for_restarting_containers_during_a_deploy():
    text = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    site = text.split("www.{$CLIPY_DOMAIN} {", 1)[1]
    api = site.split("handle /backend/* {", 1)[1].split("\n\t}", 1)[0]
    assert "uri strip_prefix /backend" in api and "reverse_proxy api:8000" in api and "lb_try_duration" in api
    assert site.count("lb_try_duration") == site.count("reverse_proxy")      # chaque relais patiente
    assert site.index("handle /backend/admin*") < site.index("handle /backend/* {")


def test_upload_parts_fit_under_the_api_body_limit():
    from clipfactory.api.videos import PART_SIZE
    text = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    api = text.split("handle /backend/* {", 1)[1].split("\n\t}", 1)[0]
    limit_mb = int(re.search(r"max_size (\d+)MB", api).group(1))
    assert limit_mb * 1024 * 1024 >= PART_SIZE * 1.5          # un morceau d'envoi passe toujours (413 sinon)
