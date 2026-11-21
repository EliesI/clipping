"""Scripts du VPS : syntaxe, refus des mauvais arguments, et logique de deploy-remote.sh avec de faux docker/curl."""
import os
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
pytestmark = pytest.mark.skipif(not (SCRIPTS / "deploy.sh").exists(), reason="scripts/ absent de l'image")
SHA = "a" * 40
PREV = "b" * 40


@pytest.mark.parametrize("name", ["deploy.sh", "deploy-remote.sh", "vps-setup.sh", "restore.sh"])
def test_syntax(name):
    assert subprocess.run(["bash", "-n", str(SCRIPTS / name)]).returncode == 0


@pytest.mark.parametrize("arg", ["", "v1.2", "zzzzzzz", "--force"])
def test_deploy_refuses_bad_tags(arg):
    r = subprocess.run(["bash", str(SCRIPTS / "deploy.sh"), *([arg] if arg else [])], capture_output=True, text=True,
                       env={**os.environ, "DEPLOY_DRY_RUN": "1"})
    assert r.returncode == 2


def test_deploy_dry_run_latest():
    r = subprocess.run(["bash", str(SCRIPTS / "deploy.sh"), "latest"], capture_output=True, text=True,
                       env={**os.environ, "DEPLOY_DRY_RUN": "1", "CLIPY_SSH": "clipy@vps"})
    assert r.returncode == 0, r.stderr
    assert "scp -q compose.prod.yaml clipy@vps:/srv/clipy/compose.prod.yaml" in r.stdout
    assert "deploy/Caddyfile clipy@vps:/srv/clipy/Caddyfile" in r.stdout and "TAG=latest" in r.stdout


def fake_bin(tmp_path: Path, health_ok: bool, db_rev: str = "", known_revs: str = "", old_io: str = "") -> Path:
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "docker").write_text(f"""#!/usr/bin/env bash
echo "docker $*" >> "{tmp_path}/calls"
case "$*" in
  *"image inspect"*) echo "{SHA}" ;;
  *"alembic_version"*) echo "{db_rev}" ;;
  *"alembic history"*) last="${{*: -1}}"; case " {known_revs} " in *" ${{last%:}} "*) exit 0 ;; *) exit 1 ;; esac ;;
  *"exec -T api curl"*) exit {0 if health_ok else 1} ;;
  *"ps -q worker-io"*) echo "{old_io}" ;;
esac
exit 0
""")
    (bin_ / "curl").write_text(f"""#!/usr/bin/env bash
echo "curl $*" >> "{tmp_path}/calls"
exit {0 if health_ok else 1}
""")
    (bin_ / "sleep").write_text("#!/usr/bin/env bash\nexit 0\n")
    for f in bin_.iterdir():
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
    return bin_


def remote(tmp_path: Path, tag: str, health_ok: bool, db_rev: str = "", known_revs: str = "",
           old_io: str = "") -> subprocess.CompletedProcess:
    srv = tmp_path / "srv"
    srv.mkdir(exist_ok=True)
    (srv / "DEPLOYED").write_text(f"{PREV}\n")
    env = {**os.environ, "PATH": f"{fake_bin(tmp_path, health_ok, db_rev, known_revs, old_io)}:{os.environ['PATH']}", "TAG": tag,
           "DIR": str(srv), "DOMAIN": "clipy.fr", "CLIPY_HEALTH_TRIES": "2", "CLIPY_HEALTH_DELAY": "0"}
    return subprocess.run(["bash", str(SCRIPTS / "deploy-remote.sh")], capture_output=True, text=True, env=env)


def test_deploy_success_records_tag_and_previous(tmp_path):
    r = remote(tmp_path, "latest", health_ok=True)
    assert r.returncode == 0, r.stderr
    srv = tmp_path / "srv"
    assert (srv / "DEPLOYED").read_text().split() == [SHA, PREV]          # latest résolu en SHA
    assert f"CLIPY_TAG={SHA}" in (srv / ".env").read_text()
    calls = (tmp_path / "calls").read_text()
    order = [calls.index(s) for s in ("pull", "backup python -m clipfactory.backup run --label predeploy",
                                      "run --rm -T migrate", "up -d --remove-orphans api web backup caddy",
                                      "caddy reload", "https://clipy.fr/backend/health")]
    assert order == sorted(order)                                       # sauvegarde, migrations, puis redémarrage


def test_rollback_skips_migration_when_database_is_newer_than_image(tmp_path):
    r = remote(tmp_path, PREV, health_ok=True, db_rev="newrev", known_revs="oldrev")
    assert r.returncode == 0, r.stderr
    assert "inconnue de cette image" in r.stderr
    calls = (tmp_path / "calls").read_text()
    assert "run --rm -T migrate\n" not in calls and "up -d --remove-orphans" in calls    # redémarre quand même


def test_deploy_migrates_when_image_knows_the_database_revision(tmp_path):
    r = remote(tmp_path, SHA, health_ok=True, db_rev="oldrev", known_revs="oldrev")
    assert r.returncode == 0, r.stderr
    assert "run --rm -T migrate\n" in (tmp_path / "calls").read_text()


def test_deploy_failure_keeps_previous_and_prints_rollback(tmp_path):
    r = remote(tmp_path, SHA, health_ok=False)
    assert r.returncode == 1
    assert (tmp_path / "srv" / "DEPLOYED").read_text().split() == [PREV]
    assert f"./scripts/deploy.sh {PREV}" in r.stderr


def test_vps_setup_settings():
    text = (SCRIPTS / "vps-setup.sh").read_text(encoding="utf-8")
    for expected in ("PasswordAuthentication no", "PermitRootLogin no", "maxretry = 5", "findtime = 10m",
                     "ufw allow 22/tcp", "ufw allow 80/tcp", "ufw allow 443/tcp", "unattended-upgrades",
                     '"max-size": "20m"', "sshd -t", "/srv/clipy"):
        assert expected in text, expected


def test_temporary_database_bridge_is_gone():
    assert not (ROOT / "deploy" / "compose.tunnel.yaml").exists()
    remote = (SCRIPTS / "deploy-remote.sh").read_text(encoding="utf-8")
    assert "FILES+=(-f compose.tunnel.yaml)" not in remote
    assert "rm -f compose.tunnel.yaml" in remote and "up -d --wait db" in remote


def test_deploy_removes_the_bridge_left_on_the_vps(tmp_path):
    srv = tmp_path / "srv"
    srv.mkdir()
    (srv / "compose.tunnel.yaml").write_text("services: {db: {ports: ['127.0.0.1:5432:5432']}}\n")
    r = remote(tmp_path, SHA, health_ok=True)
    assert r.returncode == 0, r.stderr
    assert not (srv / "compose.tunnel.yaml").exists()
    assert "COMPOSE_FILE=compose.prod.yaml\n" in (srv / ".env").read_text()
    calls = (tmp_path / "calls").read_text()
    assert "compose.tunnel.yaml" not in calls and "-f compose.prod.yaml up -d --wait db" in calls


def test_deploy_runs_to_the_end_when_piped_through_stdin(tmp_path):
    """En vrai, deploy.sh envoie le script par ssh … bash -s : un `docker compose run` qui lit l'entrée standard ne
    doit pas avaler la suite du script (le déploiement s'arrêtait après la sauvegarde, sans erreur)."""
    bin_ = fake_bin(tmp_path, health_ok=True)
    docker = bin_ / "docker"
    docker.write_text(docker.read_text().replace('exit 0\n""")', '').replace(
        '#!/usr/bin/env bash\n', '#!/usr/bin/env bash\ncase "$*" in *" run "*) cat >/dev/null ;; esac\n', 1))
    srv = tmp_path / "srv"
    srv.mkdir()
    (srv / "DEPLOYED").write_text(f"{PREV}\n")
    env = {**os.environ, "PATH": f"{bin_}:{os.environ['PATH']}", "TAG": SHA, "DIR": str(srv), "DOMAIN": "clipy.fr",
           "CLIPY_HEALTH_TRIES": "2", "CLIPY_HEALTH_DELAY": "0"}
    script = (SCRIPTS / "deploy-remote.sh").read_text()
    r = subprocess.run(["bash", "-s"], input=script, capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    assert (srv / "DEPLOYED").read_text().split() == [SHA, PREV]          # le script est allé jusqu'au bout
    assert "up -d --remove-orphans api web backup caddy" in (tmp_path / "calls").read_text()


def test_new_worker_starts_before_the_old_one_finishes_its_tasks(tmp_path):
    import time
    r = remote(tmp_path, SHA, health_ok=True, old_io="c0ffee")
    assert r.returncode == 0, r.stderr
    calls = tmp_path / "calls"
    for _ in range(50):                                   # arrêt de l'ancien lancé en arrière-plan
        if "docker rm c0ffee" in calls.read_text():
            break
        time.sleep(0.1)
    text = calls.read_text()
    steps = ["https://clipy.fr/backend/health", "--scale worker-io=2 worker-io", "docker stop -t 3600 c0ffee",
             "docker rm c0ffee"]
    assert [text.index(s) for s in steps] == sorted(text.index(s) for s in steps)


def test_deploy_moves_the_gpu_endpoint_to_the_same_commit(tmp_path):
    r = remote(tmp_path, SHA, health_ok=True)
    assert r.returncode == 0, r.stderr
    calls = (tmp_path / "calls").read_text()
    release = f"exec -T api python -m clipfactory.gpu_release ghcr.io/eliesi/clipy-gpu:{SHA}"
    assert release in calls and calls.index("https://clipy.fr/backend/health") < calls.index(release)


def test_agent_nuit_script():
    path = SCRIPTS / "agent-nuit.sh"
    assert path.stat().st_mode & stat.S_IXUSR
    lines = path.read_text(encoding="utf-8").splitlines()
    assert "set -euo pipefail" in lines
    assert subprocess.run(["bash", "-n", str(path)]).returncode == 0
    text = path.read_text(encoding="utf-8")
    assert "grep -q" not in text                       # grep -q ferme le tube : SIGPIPE sous pipefail
    assert "grep -x 'PC agent : actif' >/dev/null" in text
    assert "ssh -o BatchMode=yes" in text
    assert "up -d worker-gpu" in text and "--build" not in text   # image reconstruite à la main après un déploiement


def test_twitch_cookies_script():
    path = SCRIPTS / "twitch-cookies.sh"
    assert path.stat().st_mode & stat.S_IXUSR
    assert "set -euo pipefail" in path.read_text(encoding="utf-8").splitlines()
    assert subprocess.run(["bash", "-n", str(path)]).returncode == 0
    text = path.read_text(encoding="utf-8")
    assert "secrets/twitch-cookies.txt" in text and "auth-token" in text and "CF_TWITCH_COOKIES_B64" in text
    assert "chmod 600" in text and ".env.gpu" in text and "up -d worker-gpu" in text


def test_twitch_cookies_script_refuses_a_file_without_twitch_session(tmp_path):
    bad = tmp_path / "c.txt"
    bad.write_text("# Netscape HTTP Cookie File\n.youtube.com\tTRUE\t/\tTRUE\t0\tSAPISID\tx\n")
    r = subprocess.run(["bash", str(SCRIPTS / "twitch-cookies.sh"), str(bad)], capture_output=True, text=True,
                       env={**os.environ, "CLIPY_SSH": "nobody@127.0.0.1"}, cwd=tmp_path)
    assert r.returncode != 0 and "auth-token" in r.stdout
