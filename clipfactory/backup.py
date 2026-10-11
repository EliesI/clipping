"""Sauvegarde de la base (spec D4 §7) : pg_dump chaque nuit à 3 h (Paris), format compressé de pg_restore, envoyé
dans le bucket des sauvegardes (R2 `clipy-backups`, clé dédiée ; en local, bucket du serveur S3 de Compose). Les
sauvegardes sont gardées 30 jours (règle de cycle de vie du bucket, préfixe db/). Restauration : `restore.sh`.

    python -m clipfactory.backup run [--label predeploy]   sauvegarde maintenant
    python -m clipfactory.backup nightly                  idem, avec alerte à l'administrateur en cas d'échec
    python -m clipfactory.backup list
    python -m clipfactory.backup restore <AAAA-MM-JJ|clé> --database <nom> [--production]
    python -m clipfactory.backup lifecycle [--days 30]
    python -m clipfactory.backup loop                      service `backup` de compose.prod.yaml (puis versements
                                                          automatiques aux affiliés)
"""
import argparse
import logging
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from botocore.exceptions import ClientError
from sqlalchemy.engine import make_url

from clipfactory import blobstore
from clipfactory.settings import get_settings

log = logging.getLogger("clipfactory.backup")
PARIS = ZoneInfo("Europe/Paris")
PREFIX = "db/"
LABEL = re.compile(r"^[a-z0-9-]{1,20}$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class BackupError(Exception):
    pass


@dataclass(frozen=True)
class BackupInfo:
    key: str
    size: int
    last_modified: datetime


def _client():
    st = get_settings()
    return blobstore._client(st.s3_endpoint, st.s3_region, st.backup_access_key_id or st.s3_access_key_id,
                             st.backup_secret_access_key or st.s3_secret_access_key)


def _bucket() -> str:
    return get_settings().backup_bucket


def _ensure_bucket(client) -> None:
    try:
        client.head_bucket(Bucket=_bucket())
    except ClientError:
        if get_settings().env == "prod":       # R2 : bucket créé dans Cloudflare (tâche 20), jamais par le code
            raise BackupError(f"bucket {_bucket()} introuvable ou clé sans droit")
        client.create_bucket(Bucket=_bucket())


def _pg(database_url: str) -> tuple[list[str], dict]:
    """Arguments de connexion et environnement (mot de passe hors de la ligne de commande)."""
    u = make_url(database_url)
    args = ["-h", u.host or "db", "-p", str(u.port or 5432), "-U", u.username or "clip"]
    return args, {**os.environ, "PGPASSWORD": u.password or ""}


def run_backup(label: str | None = None, now: datetime | None = None) -> str:
    if label is not None and not LABEL.match(label):
        raise BackupError(f"étiquette invalide : {label!r} (minuscules, chiffres et -, 20 caractères au plus)")
    now = now or datetime.now(timezone.utc)
    key = f"{PREFIX}clip-{now:%Y-%m-%dT%H%M%SZ}{'-' + label if label else ''}.dump"
    url = get_settings().database_url
    args, env = _pg(url)
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "clip.dump"
        r = subprocess.run(["pg_dump", "--format=custom", "--no-owner", "--no-privileges", "-f", str(path), *args,
                            "-d", make_url(url).database], env=env, capture_output=True, text=True)
        if r.returncode != 0:
            raise BackupError(f"pg_dump : {r.stderr.strip()[:500]}")
        if path.stat().st_size == 0:
            raise BackupError("pg_dump : fichier vide")
        client = _client()
        _ensure_bucket(client)
        client.upload_file(str(path), _bucket(), key)
        size = path.stat().st_size
    log.info("sauvegarde %s envoyée (%s octets)", key, size)
    return key


def list_backups() -> list[BackupInfo]:
    client = _client()
    out: list[BackupInfo] = []
    for page in client.get_paginator("list_objects_v2").paginate(Bucket=_bucket(), Prefix=PREFIX):
        out += [BackupInfo(o["Key"], o["Size"], o["LastModified"]) for o in page.get("Contents", [])]
    return sorted(out, key=lambda b: b.key)


def find(ref: str) -> str:
    keys = [b.key for b in list_backups()]
    if ref in keys:
        return ref
    if DATE.match(ref):
        day = [k for k in keys if k.startswith(f"{PREFIX}clip-{ref}T") and not k.endswith("-prerestore.dump")]
        if day:
            return day[-1]
    raise BackupError(f"aucune sauvegarde pour {ref} (voir : python -m clipfactory.backup list)")


def restore(ref: str, database: str, *, production: bool = False) -> str:
    """Restaure la sauvegarde dans la base `database` (créée vide au préalable) ; la base de production seulement
    avec `production=True` (restore.sh --production arrête d'abord les services)."""
    url = make_url(get_settings().database_url)
    if database == url.database and not production:
        raise BackupError(f"{database} est la base en service : restore.sh --production pour la remplacer")
    key = find(ref)
    args, env = _pg(url.render_as_string(hide_password=False))
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / "clip.dump"
        _client().download_file(_bucket(), key, str(path))
        r = subprocess.run(["pg_restore", "--clean", "--if-exists", "--no-owner", "--no-privileges",
                            "--exit-on-error", *args, "-d", database, str(path)], env=env, capture_output=True,
                           text=True)
    if r.returncode != 0:
        raise BackupError(f"pg_restore : {r.stderr.strip()[:500]}")
    log.info("sauvegarde %s restaurée dans %s", key, database)
    return key


def lifecycle_rules(days: int) -> dict:
    return {"Rules": [{"ID": f"clipy-backups-{days}j", "Status": "Enabled", "Filter": {"Prefix": PREFIX},
                       "Expiration": {"Days": days}}]}


def set_lifecycle(days: int) -> None:
    _client().put_bucket_lifecycle_configuration(Bucket=_bucket(), LifecycleConfiguration=lifecycle_rules(days))


def next_run(now: datetime, hour: int) -> datetime:
    local = now.astimezone(PARIS)
    target = local.replace(hour=hour, minute=0, second=0, microsecond=0)
    if target <= local:
        target = (local + timedelta(days=1)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return target.astimezone(timezone.utc)


def _alert(text: str) -> None:
    """Alerte par la file d'e-mails ; si la base ne répond pas (cause probable de l'échec), envoi direct."""
    from clipfactory import alerts, mailer
    try:
        from clipfactory.db.session import session_factory
        with session_factory()() as s:
            alerts.admin_alert(s, "backup", text)
            s.commit()
        return
    except Exception:
        log.exception("alerte de sauvegarde par la file")
    alerts.telegram(f"⚠️ Clipy — backup\n\n{text}")
    to = get_settings().admin_email
    if to:
        try:
            mailer.send(to, mailer.render("admin_alert", "fr", {
                "kind": "backup", "text": text, "when": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}))
        except Exception:
            log.exception("alerte de sauvegarde directe")


def nightly() -> bool:
    try:
        run_backup()
        return True
    except Exception as e:
        log.exception("sauvegarde échouée")
        _alert(f"Sauvegarde de la base échouée : {e}")
        return False


def loop() -> None:
    hour = get_settings().backup_hour
    while True:
        wait = (next_run(datetime.now(timezone.utc), hour) - datetime.now(timezone.utc)).total_seconds()
        log.info("prochaine sauvegarde dans %.0f s", wait)
        time.sleep(max(1.0, wait))
        nightly()
        from clipfactory import affiliates
        affiliates.nightly_payouts()   # versements automatiques aux affiliés (Stripe Connect)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    get_settings()                                   # en prod : refus si un réglage requis manque
    p = argparse.ArgumentParser(prog="python -m clipfactory.backup")
    sub = p.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run")
    run.add_argument("--label")
    sub.add_parser("nightly")
    sub.add_parser("list")
    fnd = sub.add_parser("find")
    fnd.add_argument("ref")
    rest = sub.add_parser("restore")
    rest.add_argument("ref")
    rest.add_argument("--database", required=True)
    rest.add_argument("--production", action="store_true")
    life = sub.add_parser("lifecycle")
    life.add_argument("--days", type=int, default=get_settings().backup_retention_days)
    sub.add_parser("loop")
    a = p.parse_args(argv)
    try:
        if a.cmd == "run":
            print(run_backup(a.label))
        elif a.cmd == "nightly":
            return 0 if nightly() else 1
        elif a.cmd == "list":
            for b in list_backups():
                print(f"{b.key}  {b.size / 1e6:.1f} Mo  {b.last_modified:%Y-%m-%d %H:%M}")
        elif a.cmd == "find":
            print(find(a.ref))
        elif a.cmd == "restore":
            print(f"restaurée : {restore(a.ref, a.database, production=a.production)}")
        elif a.cmd == "lifecycle":
            try:
                set_lifecycle(a.days)
                print(f"expiration à {a.days} jours (préfixe {PREFIX}) appliquée à {_bucket()}")
            except ClientError:
                print(f"la clé n'a pas le droit de régler le bucket : dans Cloudflare (R2 > {_bucket()} > Settings > "
                      f"Object lifecycle rules), ajouter « supprimer après {a.days} jours », préfixe {PREFIX}")
        elif a.cmd == "loop":
            loop()
    except BackupError as e:
        print(f"erreur : {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
