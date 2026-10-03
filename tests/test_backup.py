import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from clipfactory import backup
from clipfactory.db.models import EmailOutbox
from clipfactory.settings import get_settings

SRC, DST = "clip_backup_src", "clip_backup_dst"
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def backup_env(monkeypatch, store):
    url = make_url(get_settings().database_url)
    server = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with server.connect() as c:
        for db in (SRC, DST):
            c.execute(text(f"DROP DATABASE IF EXISTS {db} WITH (FORCE)"))
            c.execute(text(f"CREATE DATABASE {db}"))
    src = create_engine(url.set(database=SRC))
    with src.begin() as c:
        c.execute(text("CREATE TABLE t (id int PRIMARY KEY, v text)"))
        c.execute(text("INSERT INTO t SELECT g, 'ligne ' || g FROM generate_series(1, 50) g"))
    src.dispose()
    monkeypatch.setenv("CF_DATABASE_URL", url.set(database=SRC).render_as_string(hide_password=False))
    monkeypatch.setenv("CF_BACKUP_BUCKET", "clipy-test-backups")
    get_settings.cache_clear()
    client = backup._client()
    backup._ensure_bucket(client)
    for info in backup.list_backups():
        client.delete_object(Bucket="clipy-test-backups", Key=info.key)
    yield url
    get_settings.cache_clear()
    with server.connect() as c:
        for db in (SRC, DST):
            c.execute(text(f"DROP DATABASE IF EXISTS {db} WITH (FORCE)"))
    server.dispose()


def test_backup_and_restore_on_a_disposable_database(backup_env):
    key = backup.run_backup(now=datetime(2026, 10, 3, 1, 0, tzinfo=timezone.utc))
    assert key == "db/clip-2026-10-03T010000Z.dump"
    assert [b.key for b in backup.list_backups()] == [key] and backup.list_backups()[0].size > 0
    assert backup.find("2026-10-03") == key and backup.find(key) == key
    assert backup.restore("2026-10-03", DST) == key
    dst = create_engine(backup_env.set(database=DST))
    with dst.connect() as c:
        assert c.execute(text("SELECT count(*), max(v) FROM t")).one() == (50, "ligne 9")
    dst.dispose()


def test_find_takes_latest_of_the_day_and_labels(backup_env):
    backup.run_backup(now=datetime(2026, 10, 2, 1, 0, tzinfo=timezone.utc))
    late = backup.run_backup(label="predeploy", now=datetime(2026, 10, 2, 18, 30, tzinfo=timezone.utc))
    assert late == "db/clip-2026-10-02T183000Z-predeploy.dump" and backup.find("2026-10-02") == late
    with pytest.raises(backup.BackupError, match="2026-10-05"):
        backup.find("2026-10-05")
    with pytest.raises(backup.BackupError):
        backup.run_backup(label="pas valide !")


def test_find_by_date_skips_prerestore_but_accepts_its_full_key(backup_env):
    nightly = backup.run_backup(now=datetime(2026, 10, 3, 1, 0, tzinfo=timezone.utc))
    pre = backup.run_backup(label="prerestore", now=datetime(2026, 10, 3, 18, 0, tzinfo=timezone.utc))
    assert backup.find("2026-10-03") == nightly and backup.find(pre) == pre


def test_restore_refuses_the_live_database_without_flag(backup_env):
    backup.run_backup()
    with pytest.raises(backup.BackupError, match="--production"):
        backup.restore(backup.list_backups()[-1].key, SRC)


def test_nightly_failure_alerts_admin(sf, monkeypatch):
    monkeypatch.setenv("CF_ADMIN_EMAIL", "admin@clipy.fr")
    get_settings.cache_clear()

    def boom(**_):
        raise backup.BackupError("pg_dump : connexion refusée")
    monkeypatch.setattr(backup, "run_backup", boom)
    assert backup.nightly() is False
    with sf() as s:
        [mail] = s.query(EmailOutbox).filter_by(template="admin_alert").all()
        assert mail.context["kind"] == "backup" and "connexion refusée" in mail.context["text"]
    get_settings.cache_clear()


@pytest.mark.parametrize("now, expected", [
    (datetime(2026, 10, 3, 0, 30, tzinfo=timezone.utc), datetime(2026, 10, 3, 1, 0, tzinfo=timezone.utc)),
    (datetime(2026, 10, 24, 2, 0, tzinfo=timezone.utc), datetime(2026, 10, 25, 2, 0, tzinfo=timezone.utc)),  # heure d'hiver
    (datetime(2026, 3, 28, 12, 0, tzinfo=timezone.utc), datetime(2026, 3, 29, 1, 0, tzinfo=timezone.utc)),   # heure d'été
])
def test_next_run_is_3am_paris(now, expected):
    assert backup.next_run(now, 3) == expected


def test_lifecycle_rules():
    assert backup.lifecycle_rules(30) == {"Rules": [{"ID": "clipy-backups-30j", "Status": "Enabled",
                                                     "Filter": {"Prefix": "db/"}, "Expiration": {"Days": 30}}]}


def test_restore_script_syntax_and_help():
    script = ROOT / "scripts" / "restore.sh"
    assert subprocess.run(["bash", "-n", str(script)]).returncode == 0
    out = subprocess.run(["bash", str(script), "--help"], capture_output=True, text=True)
    assert out.returncode == 0 and "--production" in out.stdout and "clip_restore_check" in out.stdout


def test_restore_script_resolves_key_before_prerestore_and_accepts_full_key(tmp_path):
    import os
    import stat
    calls = tmp_path / "calls"
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "docker").write_text(f"""#!/usr/bin/env bash
echo "docker $*" >> "{calls}"
case "$*" in *"backup find "*) echo "${{*: -1}}" | sed 's/^2026-10-03$/db\\/clip-2026-10-03T010000Z.dump/' ;; esac
exit 0
""")
    (bin_ / "docker").chmod(0o755)
    script = ROOT / "scripts" / "restore.sh"
    env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}"}

    def run(ref):
        calls.write_text("")
        r = subprocess.run(["bash", str(script), ref, "--production"], input="oui\n", capture_output=True, text=True,
                           env=env, cwd=tmp_path)
        return r, calls.read_text()

    r, log = run("2026-10-03")
    assert r.returncode == 0, r.stderr
    assert log.index("backup find 2026-10-03") < log.index("--label prerestore")
    assert "restore db/clip-2026-10-03T010000Z.dump --database clip --production" in log
    full = "db/clip-2026-10-03T020000Z-predeploy.dump"
    r, log = run(full)
    assert r.returncode == 0, r.stderr
    assert f"restore {full} --database clip --production" in log
    assert run("n'importe quoi")[0].returncode == 2
