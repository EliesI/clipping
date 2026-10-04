"""Sélection de scripts/test.sh en --dry-run (CHANGED_FILES court-circuite git)."""
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "test.sh"
pytestmark = pytest.mark.skipif(not SCRIPT.exists(), reason="scripts/ absent de l'image")

COMPLET = "docker compose run --rm test pytest -q\n"
SANS_VIDEO = 'pytest -q -m "not video and not gpu"'
E2E_SANS_VIDEO = """E2E_PYTEST_ARGS='-m "not video"'"""


def plan(files: str, *args: str) -> str:
    r = subprocess.run(["bash", str(SCRIPT), "--dry-run", *args], capture_output=True, text=True,
                       env={"PATH": "/usr/bin:/bin:/usr/local/bin", "CHANGED_FILES": files}, check=True,
                       cwd=SCRIPT.parents[1])
    return r.stdout


def test_doc_only_runs_nothing():
    out = plan("README.md docs/specs/x.md")
    assert "Rien à lancer" in out and "docker compose" not in out


def test_empty_change_runs_nothing():
    assert "Rien à lancer" in plan("")


@pytest.mark.parametrize("f", ["clipfactory/pipeline/render/encode.py", "clipfactory/media.py",
                               "config/templates/classic.yaml", "config/profiles/x.yaml",
                               "config/grades/a.yaml", "config/framing.yaml", "docker/app.Dockerfile",
                               "tests/helpers.py", "tests/pipeline/test_qa.py"])
def test_video_change_runs_everything(f):
    out = plan(f)
    assert COMPLET in out and "run --rm e2e" in out and SANS_VIDEO not in out
    assert "E2E_PYTEST_ARGS" not in out and "lighthouse" not in out


@pytest.mark.parametrize("f", ["clipfactory/api/app.py", "clipfactory/accounts.py", "clipfactory/usernames.py",
                               "clipfactory/db/models.py", "clipfactory/migrations/versions/x.py"])
def test_api_change_always_runs_all_api_tests(f):
    out = plan(f)
    assert "pytest -q tests/api" in out and "--ignore=tests/api" in out and SANS_VIDEO in out
    assert COMPLET not in out and "e2e" not in out


def test_api_change_with_video_change_is_just_full():
    out = plan("clipfactory/api/app.py clipfactory/media.py")
    assert COMPLET in out and "tests/api" not in out


def test_plain_python_skips_video_and_e2e():
    out = plan("clipfactory/queue.py tests/test_queue.py")
    assert SANS_VIDEO in out and COMPLET not in out and "e2e" not in out and "npm" not in out


def test_web_runs_site_checks_and_e2e_without_video():
    out = plan("web/src/app/page.tsx")
    assert "npm test" in out and "tsc --noEmit" in out and E2E_SANS_VIDEO in out
    assert "run --rm test" not in out


def test_e2e_video_test_runs_full_e2e_only():
    out = plan("web/e2e/test_editor.py")
    assert "run --rm e2e" in out and E2E_SANS_VIDEO not in out and "run --rm test" not in out and "npm" not in out


def test_python_and_web_together():
    out = plan("clipfactory/queue.py web/src/a.tsx")
    assert SANS_VIDEO in out and "npm test" in out and E2E_SANS_VIDEO in out


def test_tout_adds_lighthouse_last():
    out = plan("README.md", "--tout")
    assert out.index("run --rm test") < out.index("run --rm e2e") < out.index("lighthouse")


def test_sans_e2e_drops_e2e():
    out = plan("web/src/a.tsx", "--sans-e2e")
    assert "npm test" in out and "e2e" not in out.replace("sans-e2e", "")


def test_unknown_option_fails():
    r = subprocess.run(["bash", str(SCRIPT), "--nimporte"], capture_output=True, text=True, cwd=SCRIPT.parents[1])
    assert r.returncode == 2


@pytest.mark.parametrize("f", ["clipfactory/credits.py", "clipfactory/billing.py", "clipfactory/urls.py"])
def test_billing_change_runs_access_tests(f):
    assert "pytest -q tests/api" in plan(f)


@pytest.mark.parametrize("f", ["compose.prod.yaml", "deploy/Caddyfile", ".github/workflows/ci.yml",
                               "docker/web.prod.Dockerfile", ".env.prod.example", "scripts/check-deploy.sh",
                               "compose.gpu.yaml", ".env.gpu.example", "docker/gpu.prod.Dockerfile"])
def test_deploy_change_checks_deploy_files(f):
    out = plan(f)
    assert "./scripts/check-deploy.sh" in out


def test_account_modules_run_api_tests():
    for f in ("clipfactory/ratelimit.py", "clipfactory/mailer.py", "clipfactory/account_deletion.py",
              "clipfactory/legal.py"):
        assert "pytest -q tests/api" in plan(f)


def test_tout_checks_deploy_files():
    assert "./scripts/check-deploy.sh" in plan("README.md", "--tout")
