"""La migration crée exactement le schéma des modèles (base jetable, `alembic upgrade head` puis `alembic check`)."""
import os
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[2]
SCRATCH = "clip_migr_test"


@pytest.fixture
def scratch_url():
    url = os.environ.get("CF_TEST_DATABASE_URL")
    if not url:
        pytest.skip("CF_TEST_DATABASE_URL non défini")
    server = create_engine(make_url(url).set(database="postgres"), isolation_level="AUTOCOMMIT")
    with server.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {SCRATCH} WITH (FORCE)"))
        conn.execute(text(f"CREATE DATABASE {SCRATCH}"))
    yield make_url(url).set(database=SCRATCH).render_as_string(hide_password=False)
    with server.connect() as conn:
        conn.execute(text(f"DROP DATABASE IF EXISTS {SCRATCH} WITH (FORCE)"))
    server.dispose()


def alembic(url: str, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "CF_DATABASE_URL": url, "CF_ENV_FILE": ""}
    return subprocess.run(["alembic", *args], cwd=ROOT, env=env, capture_output=True, text=True)


def test_migrations_match_models(scratch_url):
    up = alembic(scratch_url, "upgrade", "head")
    assert up.returncode == 0, up.stderr
    check = alembic(scratch_url, "check")
    assert check.returncode == 0, check.stdout + check.stderr
    assert "No new upgrade operations detected" in check.stdout + check.stderr
