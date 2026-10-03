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


def _sql(url: str, stmt: str, **params):
    eng = create_engine(url)
    with eng.begin() as conn:
        rows = conn.execute(text(stmt), params).fetchall() if stmt.lstrip().upper().startswith("SELECT") \
            else conn.execute(text(stmt), params)
    eng.dispose()
    return rows


def test_paths_become_keys_and_back(scratch_url):
    assert alembic(scratch_url, "upgrade", "a7d3b1c9e5f2").returncode == 0
    _sql(scratch_url, "INSERT INTO template (id, name, config) VALUES (1, 'classic', '{}')")
    _sql(scratch_url, "INSERT INTO profile (id, name, template_id, platforms, rules) VALUES (1, 'default', 1, '{}', '{}')")
    _sql(scratch_url, "INSERT INTO video (id, profile_id, state, created_at) VALUES (3, 1, 'done', now())")
    _sql(scratch_url, "INSERT INTO moment (id, video_id, start_s, end_s, score, hook, reason, title_idea, flags, "
                      "selected, prompt_version) VALUES (1, 3, 0, 5, 8, 'h', 'r', 't', '{}', true, 'v')")
    _sql(scratch_url, "INSERT INTO clip (id, video_id, moment_id, start_s, end_s, state, plan_path) VALUES "
                      "(13, 3, 1, 0, 5, 'to_review', '/app/data/videos/3/clips/13/plan.json')")
    _sql(scratch_url, "INSERT INTO render (id, clip_id, template_id, path, duration_s, size_bytes, created_at) VALUES "
                      "(1, 13, 1, '/app/data/videos/3/clips/13/renders/classic.mp4', 5, 10, now())")
    up = alembic(scratch_url, "upgrade", "head")
    assert up.returncode == 0, up.stderr
    assert _sql(scratch_url, "SELECT path FROM render")[0][0] == "videos/3/clips/13/renders/classic.mp4"
    assert _sql(scratch_url, "SELECT plan_path, files_expired_at FROM clip")[0] == ("videos/3/clips/13/plan.json", None)
    assert _sql(scratch_url, "SELECT source_expired_at FROM video")[0][0] is None
    down = alembic(scratch_url, "downgrade", "a7d3b1c9e5f2")
    assert down.returncode == 0, down.stderr
    assert _sql(scratch_url, "SELECT path FROM render")[0][0] == "/app/data/videos/3/clips/13/renders/classic.mp4"


def test_sha256_unique_per_owner_and_back(scratch_url):
    assert alembic(scratch_url, "upgrade", "b8e4d2f6a9c1").returncode == 0
    _sql(scratch_url, "INSERT INTO template (id, name, config) VALUES (1, 'classic', '{}')")
    _sql(scratch_url, "INSERT INTO profile (id, name, template_id, platforms, rules) VALUES (1, 'default', 1, '{}', '{}')")
    _sql(scratch_url, "INSERT INTO app_user (id, email, password_hash, locale, username, created_at) VALUES "
                      "(1, 'a@ex.fr', 'x', 'fr', 'aaa', now()), (2, 'b@ex.fr', 'x', 'fr', 'bbb', now())")
    _sql(scratch_url, "INSERT INTO video (id, profile_id, state, owner_id, sha256, created_at) VALUES "
                      "(1, 1, 'done', 1, 'h1', now())")
    up = alembic(scratch_url, "upgrade", "head")
    assert up.returncode == 0, up.stderr
    assert _sql(scratch_url, "SELECT credits_reserved, range_start_s FROM video")[0] == (0, None)
    assert _sql(scratch_url, "SELECT unlimited FROM app_user WHERE id = 1")[0][0] is False
    # même empreinte pour un autre compte : accepté désormais
    _sql(scratch_url, "INSERT INTO video (id, profile_id, state, owner_id, sha256, created_at) VALUES "
                      "(2, 1, 'done', 2, 'h1', now())")
    down = alembic(scratch_url, "downgrade", "b8e4d2f6a9c1")
    assert down.returncode == 0, down.stderr
    # retour à l'unicité globale : la seconde vidéo perd son empreinte (la plus ancienne la garde)
    assert _sql(scratch_url, "SELECT id, sha256 FROM video ORDER BY id") == [(1, "h1"), (2, None)]


def test_existing_accounts_are_verified_and_finished_videos_notified(scratch_url):
    assert alembic(scratch_url, "upgrade", "c4d8e2a6f1b9").returncode == 0
    _sql(scratch_url, "INSERT INTO template (id, name, config) VALUES (1, 'classic', '{}')")
    _sql(scratch_url, "INSERT INTO profile (id, name, template_id, platforms, rules) VALUES (1, 'default', 1, '{}', '{}')")
    _sql(scratch_url, "INSERT INTO app_user (id, email, password_hash, locale, username, created_at) VALUES "
                      "(1, 'a@ex.fr', 'x', 'fr', 'aaa', '2026-01-02T03:04:05+00')")
    _sql(scratch_url, "INSERT INTO video (id, profile_id, state, owner_id, created_at) VALUES "
                      "(1, 1, 'done', 1, now()), (2, 1, 'processing', 1, now())")
    up = alembic(scratch_url, "upgrade", "head")
    assert up.returncode == 0, up.stderr
    row = _sql(scratch_url, "SELECT email_verified_at = created_at, notify_clips_ready, terms_accepted_at "
                            "FROM app_user")[0]
    assert row == (True, True, None)
    notified = _sql(scratch_url, "SELECT id, notified_at IS NOT NULL FROM video ORDER BY id")
    assert notified == [(1, True), (2, False)]     # une vidéo finie avant D4 n'enverra pas « clips prêts »
    down = alembic(scratch_url, "downgrade", "c4d8e2a6f1b9")
    assert down.returncode == 0, down.stderr
    cols = {r[0] for r in _sql(scratch_url, "SELECT column_name FROM information_schema.columns "
                                            "WHERE table_name = 'app_user'")}
    assert "email_verified_at" not in cols and "notify_clips_ready" not in cols
