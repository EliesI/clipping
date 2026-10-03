# D1 — Stockage objet — plan d'implémentation

> **Pour les agents :** sous-compétence requise : superpowers:subagent-driven-development (recommandé) ou
> superpowers:executing-plans. Les étapes utilisent des cases (`- [ ]`).

**Objectif :** les fichiers (sources, transcriptions, plans, rendus, miniatures, planches, éléments importés) quittent
`data/` pour un stockage compatible S3 — MinIO en local et en test, Cloudflare R2 en staging — ; les workers
travaillent sur des copies locales temporaires (cache borné) et le navigateur lit les fichiers par liens signés.

**Architecture :** un seul module parle au stockage (`clipfactory/blobstore.py`, boto3) ; `clipfactory/storage.py`
donne les clés et lit les petits JSON ; `clipfactory/workspace.py` fournit à chaque tâche un dossier de travail
jetable et un cache LRU des gros fichiers ; la base garde des **clés** (`videos/3/clips/13/renders/classic.mp4`) ;
l'API vérifie les droits puis répond 307 vers un lien signé ; une tâche de nettoyage applique 30 j / 90 j.

**Technologies :** Python 3.12, boto3, FastAPI, SQLAlchemy/Alembic, PostgreSQL ; MinIO (Docker) ; Next.js 16 ;
Playwright Python ; Docker Compose.

**Spec :** `docs/superpowers/specs/2026-10-03-stockage-objet-design.md`

## Contraintes globales

- Tout dans Docker : tests Python `docker compose run --rm test pytest …` (GPU : `docker compose --profile tools run
  --rm test-gpu pytest -m gpu …`) ; site `docker compose run --rm web npm test` et `… web npx tsc --noEmit` ; e2e
  `docker compose --profile tools run --rm e2e`. Après une modification Python, les conteneurs en marche ne la voient
  qu'après `docker compose restart api worker-io worker-gpu` (pas de rechargement à chaud).
- Après l'ajout de boto3 (tâche 1) : `docker compose build api worker-io worker-gpu test test-gpu` (une fois).
- Commits en français, conventional commits, messages courts, **aucune mention de Claude**, jamais de `git push`.
- **Ne jamais lire, afficher ni modifier `.env` ni `.env.staging`.** Les tests n'utilisent jamais R2.
- Ne pas modifier le compte réel `elieshariate@outlook.fr` (pseudo slydux) ni ses données, hormis la conversion
  chemins → clés de la tâche 8.
- Les tests n'écrivent que dans un bucket dont le nom commence par `clipy-test` (garde-fou de la fixture `store`).
- Valeurs exactes (spec §2) : `CF_S3_ENDPOINT=http://minio:9000`, `CF_S3_PUBLIC_ENDPOINT=http://localhost:9000`,
  `CF_S3_BUCKET=clipy-dev`, `CF_S3_REGION=us-east-1`, identifiants MinIO de dev `clipy` / `clipy-dev-secret`,
  `CF_SIGNED_URL_TTL_S=14400`, `CF_WORK_DIR=/tmp/clipfactory/work`, `CF_CACHE_DIR=/tmp/clipfactory/cache`,
  `CF_CACHE_MAX_GB=20`, `CF_MIN_FREE_GB=5`, `CF_SOURCE_RETENTION_DAYS=30`, `CF_CLIP_RETENTION_DAYS=90`,
  `CF_DEBUG_VIDEOS=false`, `CF_PRODUCT_SLUG=clipy`.
- Clés (spec §3) : `videos/<v>/source.mp4`, `videos/<v>/transcript.json`, `videos/<v>/speakers.npy`,
  `videos/<v>/clips/<c>/plan.json`, `…/renders/<modèle>.mp4`, `…/subs-<modèle>.ass`, `…/qa.png`, `…/thumb.jpg`,
  `…/assets/<fichier>`, `…/debug-<modèle>.mp4`.
- Messages d'erreur exacts : 503 `Stockage indisponible, réessaie dans un instant` ; 404 `Clip expiré` ; 404
  `Source expirée : retouche impossible`.
- Textes du site : toujours via next-intl, chaque clé dans `web/messages/fr.json` ET `web/messages/en.json`.

## Review Focus

1. **Lecteur vidéo derrière une redirection** : `<video src="/backend/…">` reçoit un 307 vers MinIO ; la lecture,
   l'avance rapide (requêtes Range) et le téléchargement doivent marcher depuis le navigateur de l'hôte (Next.js relaie
   le 307 sans le suivre) — vérifié par curl à la tâche 7 et par l'e2e de la tâche 9.
2. **Éditeur isolé (COEP)** : la source et les fichiers importés viennent d'une autre origine ; sans CORS (`*`, à cause
   de `Origin: null` après redirection) ni `crossOrigin="anonymous"`, l'aperçu reste noir — e2e éditeur (tâche 9).
3. **Reprise d'une tâche** : une ingestion relancée après l'envoi de la source (fichier de l'inbox déjà supprimé) doit
   repartir de la source stockée — test de la tâche 4.
4. **Deux tâches, un cache** : une tâche ne doit pas voir disparaître le fichier du cache qu'elle utilise quand une
   autre fait de la place — test d'éviction avec verrou (tâche 2).
5. **Données migrées** : clips, montages et éditeur existants marchent après `clip storage migrate` ; la commande est
   relançable et liste les fichiers manquants — tests de la tâche 8 et contrôle sur la pile de dev.

---

### Tâche 1 : MinIO dans Compose, réglages, module `blobstore`

**Fichiers :**
- Modifier : `pyproject.toml`, `compose.yaml`, `clipfactory/settings.py`, `clipfactory/cli.py`, `tests/conftest.py`,
  `tests/test_settings.py`, `scripts/test.sh`, `.dockerignore`, `.gitignore`
- Créer : `clipfactory/blobstore.py`, `tests/test_blobstore.py`

**Interfaces :**
- Produit : `clipfactory.blobstore` — `StorageUnavailable`, `StorageNotFound`, `ObjectInfo(size: int, etag: str,
  last_modified: datetime)`, `put_file(key, path, content_type=None)`, `put_bytes(key, data, content_type=None)`,
  `get_file(key, dest)`, `get_bytes(key) -> bytes`, `exists(key) -> bool`, `stat(key) -> ObjectInfo | None`,
  `delete(key)`, `delete_prefix(prefix) -> int`, `list_keys(prefix) -> Iterator[str]`,
  `signed_url(key, *, download_name=None, content_type=None, internal=False) -> str`, `ensure_bucket()`,
  `set_cors()`, `set_expiration(days)`, `CORS_RULES`.
- Produit : fixture pytest `store` (bucket de test vidé, dossiers de travail jetables) ; la fixture `data_dir`
  l'inclut.
- Produit : réglages `s3_*`, `signed_url_ttl_s`, `work_dir`, `cache_dir`, `cache_max_gb`, `min_free_gb`,
  `source_retention_days`, `clip_retention_days`, `debug_videos=False`, `product_slug`. `retention_days` disparaît.

- [ ] **Étape 1 : dépendance boto3**

Dans `pyproject.toml`, ajouter `"boto3>=1.35",` à la fin de `dependencies` (après `yt-dlp`).

- [ ] **Étape 2 : réglages**

Dans `clipfactory/settings.py`, remplacer les deux lignes

```python
    debug_videos: bool = True    # debug-<modèle>.mp4 dans le dossier du clip (cadrage annoté + rendu)
    retention_days: int = 30
```

par

```python
    debug_videos: bool = False   # debug-<modèle>.mp4 (cadrage annoté + rendu) envoyé dans le stockage avec le rendu
    source_retention_days: int = 30   # source, transcription et orateurs d'une vidéo
    clip_retention_days: int = 90     # fichiers d'un clip, comptés depuis son dernier rendu
```

et ajouter après `allowed_origins` :

```python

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
```

Dans `tests/test_settings.py`, remplacer `assert s.retention_days == 30` par
`assert s.source_retention_days == 30 and s.clip_retention_days == 90 and s.debug_videos is False`.

- [ ] **Étape 3 : Compose**

Dans `compose.yaml` :

1. Ancre `x-app` : remplacer `env_file` et `depends_on` par

```yaml
  env_file:
    - path: .env
      required: false
    # R2 staging : CF_EXTRA_ENV_FILE=.env.staging docker compose up -d … (les variables du conteneur priment sur .env)
    - path: ${CF_EXTRA_ENV_FILE:-.env.aucun}
      required: false
```

```yaml
  depends_on:
    db: {condition: service_healthy}
    minio-init: {condition: service_completed_successfully}
```

2. Ancre `x-gpu` : même `depends_on` (db + minio-init).
3. Service `worker-gpu` : ajouter à son `env_file` la même entrée `${CF_EXTRA_ENV_FILE:-.env.aucun}`.
4. Nouveaux services (après `db`) :

```yaml
  minio:
    image: minio/minio:RELEASE.2025-04-22T22-12-26Z
    command: server /data --console-address :9001
    environment:
      MINIO_ROOT_USER: clipy                  # identifiants de développement (local uniquement) = défauts de Settings
      MINIO_ROOT_PASSWORD: clipy-dev-secret
      MINIO_API_CORS_ALLOW_ORIGIN: "*"        # liens signés lus par le site, Origin: null après redirection (spec §6)
    volumes: ["miniodata:/data"]
    ports: ["127.0.0.1:9000:9000", "127.0.0.1:9001:9001"]
    healthcheck:
      test: ["CMD", "mc", "ready", "local"]
      interval: 5s
      retries: 10
    restart: unless-stopped

  minio-init:
    <<: *app
    command: clip storage init
    restart: "no"
    depends_on: {minio: {condition: service_healthy}}
```

Si l'étiquette d'image n'est plus téléchargeable, prendre la plus récente étiquette `RELEASE.*` disponible sur Docker
Hub et l'écrire telle quelle (jamais `latest`). Si le port 9000 de l'hôte est déjà pris (`ss -ltn | grep 9000`),
s'arrêter et le signaler.

5. Service `test` : ajouter dans `environment`
   `CF_S3_BUCKET: clipy-test` et `CF_S3_PUBLIC_ENDPOINT: http://minio:9000` (les tests ouvrent les liens signés
   depuis le conteneur). Service `test-gpu` : `CF_S3_BUCKET: clipy-test-gpu` et le même `CF_S3_PUBLIC_ENDPOINT`.
6. Services `e2e` : `depends_on: [web, db, minio]` ; `lighthouse` : `depends_on: [web, api, minio]`.
7. `volumes:` : ajouter `miniodata: {}`.

Dans `.gitignore`, sous la ligne `.env.staging` déjà présente, rien à faire ; dans `.dockerignore`, ajouter une ligne
`.env.*` après `.env`.

- [ ] **Étape 4 : écrire les tests du module (ils échouent)**

`tests/conftest.py` — ajouter, avant la fixture `data_dir`, puis faire dépendre `data_dir` de `store` :

```python
@pytest.fixture
def store(monkeypatch, tmp_path):
    """Stockage de test : bucket du service `test` (clipy-test…), vidé avant le test ; dossiers de travail jetables."""
    monkeypatch.setenv("CF_WORK_DIR", str(tmp_path / "work"))
    monkeypatch.setenv("CF_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("CF_MIN_FREE_GB", "0")
    get_settings.cache_clear()
    from clipfactory import blobstore
    if not get_settings().s3_bucket.startswith("clipy-test"):
        pytest.fail(f"bucket {get_settings().s3_bucket} refusé : les tests n'écrivent que dans clipy-test…")
    blobstore.ensure_bucket()
    blobstore.delete_prefix("")
    yield blobstore
    get_settings.cache_clear()


@pytest.fixture
def data_dir(monkeypatch, tmp_path, store):
```

(le corps de `data_dir` est inchangé).

`tests/test_blobstore.py` :

```python
import time

import httpx
import pytest

from clipfactory.settings import get_settings


def test_put_get_stat_delete(store, tmp_path):
    src = tmp_path / "a.mp4"
    src.write_bytes(b"0123456789")
    store.put_file("videos/1/source.mp4", src)
    store.put_bytes("videos/1/transcript.json", b'{"words": []}')
    assert store.exists("videos/1/source.mp4") and not store.exists("videos/1/autre.mp4")
    info = store.stat("videos/1/source.mp4")
    assert info.size == 10 and info.etag and info.last_modified is not None
    assert store.stat("absent") is None
    assert store.get_bytes("videos/1/transcript.json") == b'{"words": []}'
    dest = tmp_path / "sortie" / "b.mp4"
    store.get_file("videos/1/source.mp4", dest)
    assert dest.read_bytes() == b"0123456789"
    assert [p.name for p in dest.parent.iterdir()] == ["b.mp4"]          # aucun fichier partiel laissé
    store.delete("videos/1/source.mp4")
    store.delete("videos/1/source.mp4")                                  # supprimer un absent : sans erreur
    assert not store.exists("videos/1/source.mp4")


def test_missing_object_raises_not_found(store, tmp_path):
    with pytest.raises(store.StorageNotFound):
        store.get_bytes("videos/9/absent.json")
    with pytest.raises(store.StorageNotFound):
        store.get_file("videos/9/absent.mp4", tmp_path / "x.mp4")
    assert not (tmp_path / "x.mp4").exists()


def test_list_and_delete_prefix(store):
    for k in ("videos/1/clips/2/plan.json", "videos/1/clips/2/assets/a.png", "videos/1/clips/3/plan.json"):
        store.put_bytes(k, b"x")
    assert sorted(store.list_keys("videos/1/clips/2/")) == ["videos/1/clips/2/assets/a.png", "videos/1/clips/2/plan.json"]
    assert store.delete_prefix("videos/1/clips/2/") == 2
    assert list(store.list_keys("videos/1/")) == ["videos/1/clips/3/plan.json"]


def test_signed_url_downloads_with_name_and_type(store):
    store.put_bytes("videos/1/clips/2/renders/classic.mp4", b"mp4data", "video/mp4")
    url = store.signed_url("videos/1/clips/2/renders/classic.mp4", download_name="clipy-clip-2.mp4",
                           content_type="video/mp4")
    assert url.startswith(get_settings().s3_public_endpoint)
    r = httpx.get(url)
    assert r.status_code == 200 and r.content == b"mp4data"
    assert r.headers["content-disposition"] == 'attachment; filename="clipy-clip-2.mp4"'
    assert r.headers["content-type"] == "video/mp4"
    # lecture en ligne : pas de Content-Disposition imposé, lecture par morceaux (Range) acceptée
    r = httpx.get(store.signed_url("videos/1/clips/2/renders/classic.mp4"), headers={"Range": "bytes=0-2"})
    assert r.status_code == 206 and r.content == b"mp4" and "attachment" not in r.headers.get("content-disposition", "")


def test_signed_url_expires(store, monkeypatch):
    store.put_bytes("k.txt", b"x")
    monkeypatch.setenv("CF_SIGNED_URL_TTL_S", "1")
    get_settings.cache_clear()
    url = store.signed_url("k.txt")
    time.sleep(2.5)
    assert httpx.get(url).status_code == 403


def test_internal_url_uses_internal_endpoint(store):
    store.put_bytes("k.txt", b"x")
    assert store.signed_url("k.txt", internal=True).startswith(get_settings().s3_endpoint)


def test_unreachable_endpoint_raises_unavailable(store, monkeypatch):
    monkeypatch.setenv("CF_S3_ENDPOINT", "http://127.0.0.1:1")
    get_settings.cache_clear()
    with pytest.raises(store.StorageUnavailable):
        store.get_bytes("k.txt")
    with pytest.raises(store.StorageUnavailable):
        store.exists("k.txt")


def test_cors_rules_allow_any_origin_for_media():
    from clipfactory.blobstore import CORS_RULES
    rule = CORS_RULES["CORSRules"][0]
    assert rule["AllowedOrigins"] == ["*"] and set(rule["AllowedMethods"]) == {"GET", "HEAD"}
    assert {"Content-Range", "Accept-Ranges", "Content-Length"} <= set(rule["ExposeHeaders"])
```

- [ ] **Étape 5 : lancer les tests pour les voir échouer**

`docker compose build test && docker compose run --rm test pytest -q tests/test_blobstore.py`
Attendu : échec à l'import (`No module named 'clipfactory.blobstore'`).

- [ ] **Étape 6 : écrire `clipfactory/blobstore.py`**

```python
"""Stockage objet compatible S3 (MinIO en local, Cloudflare R2 en ligne) : seul module qui lui parle.

Clés : voir clipfactory/storage.py. Les erreurs passagères deviennent StorageUnavailable (tâche réessayée, API 503),
un objet absent StorageNotFound (API 404).
"""
import mimetypes
import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import boto3
from boto3.exceptions import S3UploadFailedError
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from clipfactory.settings import get_settings

# Toute origine : une redirection de l'API vers le stockage fait envoyer « Origin: null » au navigateur ; les liens
# sont protégés par leur signature, pas par CORS.
CORS_RULES = {"CORSRules": [{
    "AllowedOrigins": ["*"], "AllowedMethods": ["GET", "HEAD"], "AllowedHeaders": ["Range"],
    "ExposeHeaders": ["Content-Length", "Content-Range", "Accept-Ranges", "ETag"], "MaxAgeSeconds": 3600,
}]}


class StorageUnavailable(Exception):
    """Stockage injoignable ou en erreur passagère : la tâche est réessayée, l'API répond 503."""


class StorageNotFound(Exception):
    """Objet absent du stockage."""


@dataclass(frozen=True)
class ObjectInfo:
    size: int
    etag: str
    last_modified: datetime


@lru_cache(maxsize=8)
def _client(endpoint: str, region: str, key_id: str, secret: str):
    cfg = Config(signature_version="s3v4", s3={"addressing_style": "path"},
                 retries={"max_attempts": 3, "mode": "standard"}, connect_timeout=5, read_timeout=60)
    return boto3.client("s3", endpoint_url=endpoint, region_name=region, aws_access_key_id=key_id,
                        aws_secret_access_key=secret, config=cfg)


def _s3(public: bool = False):
    s = get_settings()
    return _client(s.s3_public_endpoint if public else s.s3_endpoint, s.s3_region, s.s3_access_key_id,
                   s.s3_secret_access_key)


def _bucket() -> str:
    return get_settings().s3_bucket


@contextmanager
def _errors(key: str) -> Iterator[None]:
    try:
        yield
    except ClientError as e:
        code = str(e.response.get("Error", {}).get("Code", ""))
        status = e.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
        if code == "NoSuchBucket":
            raise StorageUnavailable(f"bucket {_bucket()} absent") from e
        if code in ("404", "NoSuchKey", "NotFound") or status == 404:
            raise StorageNotFound(key) from e
        if status >= 500 or code in ("SlowDown", "ServiceUnavailable", "InternalError", "RequestTimeout"):
            raise StorageUnavailable(f"{code or status} sur {key}") from e
        raise
    except (BotoCoreError, S3UploadFailedError) as e:   # réseau, délai, point d'accès injoignable, envoi interrompu
        raise StorageUnavailable(f"{type(e).__name__} sur {key} : {e}") from e


def _type(key: str, content_type: str | None) -> str:
    return content_type or mimetypes.guess_type(key)[0] or "application/octet-stream"


def put_file(key: str, path: Path, content_type: str | None = None) -> None:
    """Envoi complet puis visible (envoi en plusieurs parties pour les gros fichiers, finalisé d'un coup)."""
    with _errors(key):
        _s3().upload_file(str(path), _bucket(), key, ExtraArgs={"ContentType": _type(key, content_type)})


def put_bytes(key: str, data: bytes, content_type: str | None = None) -> None:
    with _errors(key):
        _s3().put_object(Bucket=_bucket(), Key=key, Body=data, ContentType=_type(key, content_type))


def get_file(key: str, dest: Path) -> None:
    """Écrit l'objet dans `dest` de façon atomique (fichier partiel caché, renommé à la fin)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.{uuid.uuid4().hex}.part")
    try:
        with _errors(key):
            _s3().download_file(_bucket(), key, str(tmp))
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def get_bytes(key: str) -> bytes:
    with _errors(key):
        return _s3().get_object(Bucket=_bucket(), Key=key)["Body"].read()


def stat(key: str) -> ObjectInfo | None:
    try:
        with _errors(key):
            head = _s3().head_object(Bucket=_bucket(), Key=key)
    except StorageNotFound:
        return None
    return ObjectInfo(size=head["ContentLength"], etag=head["ETag"].strip('"'), last_modified=head["LastModified"])


def exists(key: str) -> bool:
    return stat(key) is not None


def delete(key: str) -> None:
    with _errors(key):
        _s3().delete_object(Bucket=_bucket(), Key=key)


def list_keys(prefix: str) -> Iterator[str]:
    with _errors(prefix):
        for page in _s3().get_paginator("list_objects_v2").paginate(Bucket=_bucket(), Prefix=prefix):
            for obj in page.get("Contents", []):
                yield obj["Key"]


def delete_prefix(prefix: str) -> int:
    keys = list(list_keys(prefix))
    for i in range(0, len(keys), 1000):
        with _errors(prefix):
            _s3().delete_objects(Bucket=_bucket(), Delete={"Objects": [{"Key": k} for k in keys[i:i + 1000]],
                                                           "Quiet": True})
    return len(keys)


def signed_url(key: str, *, download_name: str | None = None, content_type: str | None = None,
               internal: bool = False) -> str:
    """Lien de lecture signé, valable CF_SIGNED_URL_TTL_S. Calculé localement (aucun appel au stockage).
    `download_name` force le téléchargement sous ce nom ; `internal` : adresse vue depuis les conteneurs (ffmpeg)."""
    params = {"Bucket": _bucket(), "Key": key}
    if download_name:
        params["ResponseContentDisposition"] = f'attachment; filename="{download_name}"'
    if content_type:
        params["ResponseContentType"] = content_type
    return _s3(public=not internal).generate_presigned_url("get_object", Params=params,
                                                           ExpiresIn=get_settings().signed_url_ttl_s)


def ensure_bucket() -> None:
    """Crée le bucket s'il manque (MinIO) ; sur R2 il existe déjà et la clé n'a pas le droit d'en créer."""
    try:
        with _errors(_bucket()):
            _s3().head_bucket(Bucket=_bucket())
    except StorageNotFound:
        with _errors(_bucket()):
            _s3().create_bucket(Bucket=_bucket())


def set_cors() -> None:
    with _errors(_bucket()):
        _s3().put_bucket_cors(Bucket=_bucket(), CORSConfiguration=CORS_RULES)


def set_expiration(days: int) -> None:
    """Filet de sécurité : le stockage supprime tout objet plus vieux que `days` jours."""
    with _errors(_bucket()):
        _s3().put_bucket_lifecycle_configuration(Bucket=_bucket(), LifecycleConfiguration={"Rules": [{
            "ID": f"expiration-{days}j", "Status": "Enabled", "Filter": {"Prefix": ""},
            "Expiration": {"Days": days}}]})
```

`head_bucket` sur un bucket absent répond une erreur 404 sans code `NoSuchBucket` : `_errors` la traduit en
`StorageNotFound`, d'où la création. Si MinIO répond `NoSuchBucket` (donc `StorageUnavailable`), attraper aussi ce
cas dans `ensure_bucket` (vérifier en lançant le test une première fois sur un bucket neuf).

- [ ] **Étape 7 : commande `clip storage init`**

Dans `clipfactory/cli.py`, ajouter à la fin :

```python
storage_app = typer.Typer(help="Stockage objet (MinIO en local, R2 en ligne) ; à lancer dans le conteneur api : "
                               "docker compose exec api clip storage …", no_args_is_help=True)
app.add_typer(storage_app, name="storage")


@storage_app.command("init")
def storage_init() -> None:
    """Crée le bucket s'il manque (service minio-init de Compose)."""
    from clipfactory import blobstore
    blobstore.ensure_bucket()
    typer.echo(f"bucket {get_settings().s3_bucket} prêt")
```

- [ ] **Étape 8 : tests sélectifs**

Dans `scripts/test.sh` : `BASE="${BASE:-saas}"` → `BASE="${BASE:-develop}"` et le commentaire « (défaut : saas) » →
« (défaut : develop) » ; dans `VIDEO_RE`, ajouter `clipfactory/blobstore\.py$|clipfactory/workspace\.py$|clipfactory/storage\.py$|`
juste après `^(clipfactory/pipeline/|`. Mettre à jour `tests/test_script_tests.py` si un test y vérifie la base par
défaut ou la liste des motifs (le lancer : `docker compose run --rm test pytest -q tests/test_script_tests.py`).

- [ ] **Étape 9 : lancer les tests**

`docker compose build api worker-io worker-gpu test test-gpu && docker compose run --rm test pytest -q tests/test_blobstore.py tests/test_settings.py tests/test_script_tests.py`
Attendu : tout passe. Puis `docker compose up -d minio minio-init && docker compose logs minio-init` → « bucket
clipy-dev prêt ».

- [ ] **Étape 10 : commit**

```bash
git add pyproject.toml compose.yaml clipfactory/settings.py clipfactory/blobstore.py clipfactory/cli.py \
  tests/conftest.py tests/test_blobstore.py tests/test_settings.py scripts/test.sh tests/test_script_tests.py .dockerignore
git commit -m "feat(stockage): MinIO dans Compose et module blobstore"
```

---

### Tâche 2 : clés, lecture des JSON, dossier de travail et cache

**Fichiers :**
- Modifier : `clipfactory/storage.py`, `clipfactory/errors.py`, `clipfactory/workers/run.py`, `tests/helpers.py`,
  `tests/test_storage.py`, `tests/test_worker.py`
- Créer : `clipfactory/workspace.py`, `tests/test_workspace.py`

**Interfaces :**
- Consomme : `clipfactory.blobstore` (tâche 1).
- Produit (`clipfactory.storage`) : `source_key(v)`, `transcript_key(v)`, `speakers_key(v)`, `video_prefix(v)`,
  `clip_prefix(v, c)`, `plan_key(v, c)`, `render_key(v, c, tpl)`, `subs_key(v, c, tpl)`, `qa_key(v, c)`,
  `thumb_key(v, c)`, `debug_key(v, c, tpl)`, `assets_prefix(v, c)`, `asset_key(v, c, name)`,
  `read_transcript(video_id) -> dict`, `read_plan(clip) -> ClipPlan | None`, `put_json(key, text: str)`,
  `atomic_path` (inchangé). `video_dir`, `clip_dir`, `assets_dir`, `atomic_write_text` restent **jusqu'à la tâche 7**
  (appelants pas encore convertis), puis sont supprimés.
- Produit (`clipfactory.workspace`) : `workspace(task) -> ContextManager[Workspace]` ; `Workspace.dir: Path`,
  `Workspace.path(name) -> Path`, `Workspace.fetch(key) -> Path`, `Workspace.publish(path, key, content_type=None)` ;
  `CACHE_MIN_BYTES`, `evict(cache_dir, max_bytes)`.
- Produit (`clipfactory.errors`) : `LowDisk(QuotaExceeded)`.
- Produit (`tests/helpers.py`) : `put_json(key, data)`, `put_test_video(key, tmp_dir, **kwargs) -> Path`.

- [ ] **Étape 1 : tests (ils échouent)**

Ajouter à `tests/test_storage.py` (garder les tests existants pour l'instant) :

```python
from clipfactory import storage


def test_keys():
    assert storage.source_key(3) == "videos/3/source.mp4"
    assert storage.transcript_key(3) == "videos/3/transcript.json"
    assert storage.speakers_key(3) == "videos/3/speakers.npy"
    assert storage.video_prefix(3) == "videos/3/"
    assert storage.clip_prefix(3, 13) == "videos/3/clips/13/"
    assert storage.plan_key(3, 13) == "videos/3/clips/13/plan.json"
    assert storage.render_key(3, 13, "classic") == "videos/3/clips/13/renders/classic.mp4"
    assert storage.subs_key(3, 13, "classic") == "videos/3/clips/13/subs-classic.ass"
    assert storage.qa_key(3, 13) == "videos/3/clips/13/qa.png"
    assert storage.thumb_key(3, 13) == "videos/3/clips/13/thumb.jpg"
    assert storage.debug_key(3, 13, "classic") == "videos/3/clips/13/debug-classic.mp4"
    assert storage.assets_prefix(3, 13) == "videos/3/clips/13/assets/"
    assert storage.asset_key(3, 13, "a.png") == "videos/3/clips/13/assets/a.png"


def test_read_transcript_follows_object_changes(store):
    storage.put_json(storage.transcript_key(5), '{"words": [1]}')
    assert storage.read_transcript(5) == {"words": [1]}
    storage.put_json(storage.transcript_key(5), '{"words": [2]}')
    assert storage.read_transcript(5) == {"words": [2]}          # cache invalidé par l'etag


def test_read_plan(store):
    class C:
        plan_path = None
    assert storage.read_plan(C()) is None
```

`tests/test_workspace.py` :

```python
import os

import pytest

from clipfactory import blobstore, workspace
from clipfactory.errors import LowDisk
from clipfactory.settings import get_settings


class T:
    id = 42


def test_workdir_removed_even_on_error(store):
    with pytest.raises(RuntimeError):
        with workspace.workspace(T()) as ws:
            (ws.path("x.mp4")).write_bytes(b"partiel")
            raise RuntimeError("boom")
    assert list(get_settings().work_dir.iterdir()) == []


def test_small_files_go_to_workdir(store):
    store.put_bytes("videos/1/transcript.json", b"{}")
    with workspace.workspace(T()) as ws:
        p = ws.fetch("videos/1/transcript.json")
        assert p.read_bytes() == b"{}" and p.is_relative_to(ws.dir)
    assert not get_settings().cache_dir.exists() or list(get_settings().cache_dir.iterdir()) == []


def test_missing_key_raises_not_found(store):
    with workspace.workspace(T()) as ws, pytest.raises(blobstore.StorageNotFound):
        ws.fetch("videos/1/absent.mp4")


def test_big_files_are_cached_and_refreshed(store, monkeypatch):
    monkeypatch.setattr(workspace, "CACHE_MIN_BYTES", 4)
    calls = []
    real = blobstore.get_file
    monkeypatch.setattr(blobstore, "get_file", lambda k, d: (calls.append(k), real(k, d)))
    store.put_bytes("videos/1/source.mp4", b"version-1")
    for _ in range(2):
        with workspace.workspace(T()) as ws:
            p = ws.fetch("videos/1/source.mp4")
            assert p.read_bytes() == b"version-1" and p.is_relative_to(get_settings().cache_dir)
    assert calls == ["videos/1/source.mp4"]                               # téléchargé une seule fois
    store.put_bytes("videos/1/source.mp4", b"version-2")                  # nouvel etag : nouvelle copie
    with workspace.workspace(T()) as ws:
        assert ws.fetch("videos/1/source.mp4").read_bytes() == b"version-2"
    assert len(calls) == 2


def test_eviction_spares_files_in_use(store, monkeypatch):
    monkeypatch.setattr(workspace, "CACHE_MIN_BYTES", 4)
    monkeypatch.setenv("CF_CACHE_MAX_GB", str(15 / 1024**3))             # 15 octets : un seul fichier tient
    get_settings.cache_clear()
    store.put_bytes("videos/1/source.mp4", b"A" * 10)
    store.put_bytes("videos/2/source.mp4", b"B" * 10)
    with workspace.workspace(T()) as ws:
        a = ws.fetch("videos/1/source.mp4")
    with workspace.workspace(T()) as ws:
        b = ws.fetch("videos/2/source.mp4")
        assert not a.exists() and b.exists()                              # A libre : évincé ; B en cours : gardé
        with workspace.workspace(T()) as ws2:
            a2 = ws2.fetch("videos/1/source.mp4")
            assert a2.exists() and b.exists()                             # B utilisé par l'autre tâche : épargné


def test_low_disk_postpones_task(store, monkeypatch):
    monkeypatch.setenv("CF_MIN_FREE_GB", "1000000")
    get_settings.cache_clear()
    with pytest.raises(LowDisk) as e:
        with workspace.workspace(T()):
            pass
    assert "espace disque insuffisant" in str(e.value)


def test_publish_sends_file(store):
    with workspace.workspace(T()) as ws:
        out = ws.path("classic.mp4")
        out.write_bytes(b"rendu")
        ws.publish(out, "videos/1/clips/2/renders/classic.mp4")
    assert store.get_bytes("videos/1/clips/2/renders/classic.mp4") == b"rendu"
```

Dans `tests/test_worker.py`, ajouter un test : un handler qui lève `LowDisk(utcnow() + timedelta(minutes=5),
"espace disque insuffisant")` laisse la tâche en `waiting_quota` avec `attempts == 0` et `not_before` dans environ
5 minutes (reprendre la forme des tests existants de `QuotaExceeded` dans ce fichier).

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_storage.py tests/test_workspace.py tests/test_worker.py`
Attendu : `AttributeError`/`ImportError` (fonctions et module absents).

- [ ] **Étape 3 : `clipfactory/errors.py`** — ajouter :

```python
class LowDisk(QuotaExceeded):
    """Disque de travail presque plein : la tâche est reportée sans compter de tentative."""
```

- [ ] **Étape 4 : `clipfactory/storage.py`**

Remplacer la docstring par `"""Clés des fichiers dans le stockage objet, lecture des petits JSON, écriture atomique
locale."""` et ajouter (après les imports existants ; garder `video_dir`, `clip_dir`, `assets_dir`, `atomic_path`,
`atomic_write_text` jusqu'à la tâche 7) :

```python
import threading
from collections import OrderedDict

from clipfactory import blobstore


def video_prefix(video_id: int) -> str:
    return f"videos/{video_id}/"


def source_key(video_id: int) -> str:
    return f"videos/{video_id}/source.mp4"


def transcript_key(video_id: int) -> str:
    return f"videos/{video_id}/transcript.json"


def speakers_key(video_id: int) -> str:
    return f"videos/{video_id}/speakers.npy"


def clip_prefix(video_id: int, clip_id: int) -> str:
    return f"videos/{video_id}/clips/{clip_id}/"


def plan_key(video_id: int, clip_id: int) -> str:
    return f"{clip_prefix(video_id, clip_id)}plan.json"


def render_key(video_id: int, clip_id: int, template: str) -> str:
    return f"{clip_prefix(video_id, clip_id)}renders/{template}.mp4"


def subs_key(video_id: int, clip_id: int, template: str) -> str:
    return f"{clip_prefix(video_id, clip_id)}subs-{template}.ass"


def debug_key(video_id: int, clip_id: int, template: str) -> str:
    return f"{clip_prefix(video_id, clip_id)}debug-{template}.mp4"


def qa_key(video_id: int, clip_id: int) -> str:
    return f"{clip_prefix(video_id, clip_id)}qa.png"


def thumb_key(video_id: int, clip_id: int) -> str:
    return f"{clip_prefix(video_id, clip_id)}thumb.jpg"


def assets_prefix(video_id: int, clip_id: int) -> str:
    """Fichiers importés dans l'éditeur (B-roll, musiques) pour ce clip."""
    return f"{clip_prefix(video_id, clip_id)}assets/"


def asset_key(video_id: int, clip_id: int, name: str) -> str:
    return f"{assets_prefix(video_id, clip_id)}{name}"


def put_json(key: str, text: str) -> None:
    blobstore.put_bytes(key, text.encode("utf-8"), "application/json")


# Petits JSON relus souvent (aperçu de l'éditeur à chaque retouche) : gardés en mémoire tant que l'etag ne change pas.
_JSON_CACHE: OrderedDict[str, tuple[str, bytes]] = OrderedDict()
_JSON_LOCK = threading.Lock()
_JSON_MAX = 32


def _read_cached(key: str) -> bytes:
    info = blobstore.stat(key)
    if info is None:
        raise blobstore.StorageNotFound(key)
    with _JSON_LOCK:
        hit = _JSON_CACHE.get(key)
        if hit is not None and hit[0] == info.etag:
            _JSON_CACHE.move_to_end(key)
            return hit[1]
    data = blobstore.get_bytes(key)
    with _JSON_LOCK:
        _JSON_CACHE[key] = (info.etag, data)
        _JSON_CACHE.move_to_end(key)
        while len(_JSON_CACHE) > _JSON_MAX:
            _JSON_CACHE.popitem(last=False)
    return data


def read_transcript(video_id: int) -> dict:
    return json.loads(_read_cached(transcript_key(video_id)))


def read_plan(clip):
    """Plan d'analyse du clip (`ClipPlan`), ou None s'il n'a pas encore été analysé."""
    if not clip.plan_path:
        return None
    from clipfactory.pipeline.analyze.plan import ClipPlan
    return ClipPlan.model_validate_json(_read_cached(clip.plan_path))
```

(ajouter `import json` en tête ; la clé lue par `read_plan` est `clip.plan_path`, qui contient une clé depuis la
tâche 3). Le cache est invalidé par l'etag : une transcription réécrite est relue.

- [ ] **Étape 5 : `clipfactory/workspace.py`**

```python
"""Dossier de travail d'une tâche (supprimé à la fin, même en cas d'erreur) et cache local des gros fichiers du
stockage objet (sources, rendus, fichiers importés), partagé par les tâches d'un même worker.

Cache : un fichier par (clé, etag), éviction des moins récemment utilisés au-delà de CF_CACHE_MAX_GB. Une tâche garde
un verrou partagé sur chaque fichier du cache qu'elle utilise : l'éviction (verrou exclusif non bloquant) l'épargne.
"""
import fcntl
import hashlib
import os
import shutil
import uuid
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from datetime import timedelta
from pathlib import Path

from clipfactory import blobstore
from clipfactory.errors import LowDisk
from clipfactory.settings import get_settings

CACHE_MIN_BYTES = 8 * 1024 * 1024   # en dessous : copie simple dans le dossier de travail
LOW_DISK_RETRY = timedelta(minutes=5)
GB = 1024 ** 3


def _cache_files(cache: Path) -> list[Path]:
    return [p for p in cache.iterdir() if p.is_file() and p.suffix != ".lock" and not p.name.startswith(".")]


def evict(cache: Path, max_bytes: float) -> None:
    """Supprime les fichiers du cache les moins récemment utilisés tant que le total dépasse `max_bytes`, sauf ceux
    qu'une tâche utilise encore."""
    files = sorted(_cache_files(cache), key=lambda p: p.stat().st_mtime)
    total = sum(p.stat().st_size for p in files)
    for p in files:
        if total <= max_bytes:
            return
        with open(cache / f"{p.name[:64]}.lock", "a+") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                continue                     # utilisé par une tâche en cours
            size = p.stat().st_size
            p.unlink(missing_ok=True)
            total -= size


class Workspace:
    def __init__(self, root: Path, stack: ExitStack):
        self.dir = root
        self._stack = stack

    def path(self, name: str) -> Path:
        """Chemin d'un fichier produit par la tâche dans son dossier de travail."""
        return self.dir / name

    def fetch(self, key: str) -> Path:
        """Chemin local du fichier de `key` (StorageNotFound s'il n'existe pas)."""
        info = blobstore.stat(key)
        if info is None:
            raise blobstore.StorageNotFound(key)
        if info.size < CACHE_MIN_BYTES:
            dest = self.dir / "in" / key
            blobstore.get_file(key, dest)
            return dest
        return self._cached(key, info.etag)

    def _cached(self, key: str, etag: str) -> Path:
        settings = get_settings()
        cache = settings.cache_dir
        cache.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(f"{key}\0{etag}".encode()).hexdigest()
        path = cache / f"{digest}{Path(key).suffix}"
        lock = self._stack.enter_context(open(cache / f"{digest}.lock", "a+"))
        fcntl.flock(lock, fcntl.LOCK_EX)     # une seule copie à la fois du même fichier
        try:
            if path.exists():
                os.utime(path)               # récemment utilisé : évincé en dernier
            else:
                blobstore.get_file(key, path)
        finally:
            fcntl.flock(lock, fcntl.LOCK_SH)   # gardé jusqu'à la fin de la tâche
        evict(cache, settings.cache_max_gb * GB)
        return path

    def publish(self, path: Path, key: str, content_type: str | None = None) -> None:
        """Envoie un résultat dans le stockage (visible seulement une fois complet)."""
        blobstore.put_file(key, path, content_type)


@contextmanager
def workspace(task) -> Iterator[Workspace]:
    """Dossier de travail de la tâche ; reporte la tâche (LowDisk) si le disque de travail est presque plein."""
    from clipfactory.queue import utcnow

    settings = get_settings()
    settings.work_dir.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(settings.work_dir).free
    if free < settings.min_free_gb * GB:
        raise LowDisk(utcnow() + LOW_DISK_RETRY,
                      f"espace disque insuffisant ({free / GB:.1f} Go libres, {settings.min_free_gb:g} Go requis) : "
                      f"tâche reportée de {LOW_DISK_RETRY.seconds // 60} min")
    root = settings.work_dir / f"{task.id}-{uuid.uuid4().hex[:8]}"
    root.mkdir()
    try:
        with ExitStack() as stack:
            yield Workspace(root, stack)
    finally:
        shutil.rmtree(root, ignore_errors=True)
```

- [ ] **Étape 6 : journal des tâches reportées**

Dans `clipfactory/workers/run.py`, au début du bloc `except QuotaExceeded as e:` de `process_one`, ajouter
`log.warning("tâche %s reportée jusqu'à %s : %s", task_id, e.until.isoformat(), e)`.

- [ ] **Étape 7 : aides de test** — dans `tests/helpers.py`, ajouter :

```python
def put_json(key: str, data) -> None:
    """Écrit un JSON dans le stockage de test (fixture `store`)."""
    import json
    from clipfactory import blobstore
    blobstore.put_bytes(key, json.dumps(data, ensure_ascii=False).encode(), "application/json")


def put_test_video(key: str, tmp_dir: Path, **kwargs) -> Path:
    """Vidéo de test envoyée dans le stockage sous `key` ; renvoie la copie locale (pour sonder sa durée, etc.)."""
    from clipfactory import blobstore
    path = make_test_video(tmp_dir / key.replace("/", "_"), **kwargs)
    blobstore.put_file(key, path)
    return path
```

- [ ] **Étape 8 : lancer les tests**

`docker compose run --rm test pytest -q tests/test_storage.py tests/test_workspace.py tests/test_worker.py`
Attendu : tout passe.

- [ ] **Étape 9 : commit**

```bash
git add clipfactory/storage.py clipfactory/workspace.py clipfactory/errors.py clipfactory/workers/run.py \
  tests/helpers.py tests/test_storage.py tests/test_workspace.py tests/test_worker.py
git commit -m "feat(stockage): clés, dossier de travail et cache des workers"
```

---

### Tâche 3 : base — clés au lieu de chemins, marqueurs d'expiration

**Fichiers :**
- Créer : `clipfactory/migrations/versions/b8e4d2f6a9c1_stockage_objet.py`
- Modifier : `clipfactory/db/models.py`, `tests/db/test_migrations.py`

**Interfaces :**
- Produit : `Video.source_expired_at: datetime | None`, `Clip.files_expired_at: datetime | None` ; `Render.path` et
  `Clip.plan_path` contiennent des clés ; `Render.created_at` = date du dernier rendu.

- [ ] **Étape 1 : test de la migration (il échoue)**

Ajouter à `tests/db/test_migrations.py` :

```python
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
    _sql(scratch_url, "INSERT INTO profile (id, name, template_id, platforms, rules) VALUES (1, 'default', 1, '[]', '{}')")
    _sql(scratch_url, "INSERT INTO video (id, profile_id, state, created_at) VALUES (3, 1, 'done', now())")
    _sql(scratch_url, "INSERT INTO moment (id, video_id, start_s, end_s, score, hook, reason, title_idea, flags, "
                      "selected, prompt_version) VALUES (1, 3, 0, 5, 8, 'h', 'r', 't', '[]', true, 'v')")
    _sql(scratch_url, "INSERT INTO clip (id, video_id, moment_id, start_s, end_s, state, plan_path) VALUES "
                      "(13, 3, 1, 0, 5, 'to_review', '/app/data/videos/3/clips/13/plan.json')")
    _sql(scratch_url, "INSERT INTO render (id, clip_id, template_id, path, duration_s, size_bytes, created_at) VALUES "
                      "(1, 13, 1, '/app/data/videos/3/clips/13/renders/classic.mp4', 5, 10, now())")
    up = alembic(scratch_url, "upgrade", "head")
    assert up.returncode == 0, up.stderr
    assert _sql(scratch_url, "SELECT path FROM render")[0][0] == "videos/3/clips/13/renders/classic.mp4"
    assert _sql(scratch_url, "SELECT plan_path, files_expired_at FROM clip")[0] == ("videos/3/clips/13/plan.json", None)
    assert _sql(scratch_url, "SELECT source_expired_at FROM video")[0][0] is None
    down = alembic(scratch_url, "downgrade", "-1")
    assert down.returncode == 0, down.stderr
    assert _sql(scratch_url, "SELECT path FROM render")[0][0] == "/app/data/videos/3/clips/13/renders/classic.mp4"
```

Les colonnes non nulles des tables (`template`, `profile`, `video`, `moment`, `clip`, `render`) sont celles de la
migration initiale et des suivantes ; si une insertion échoue pour une colonne non nulle oubliée, la compléter avec
une valeur simple (pas de changement de schéma).

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/db/test_migrations.py` — attendu : `test_paths_become_keys_and_back`
échoue (chemin inchangé) ; `test_migrations_match_models` passe encore.

- [ ] **Étape 3 : modèles** — dans `clipfactory/db/models.py` :

- `Video` : après `cam_box`, ajouter
  `source_expired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # source supprimée (rétention)`
- `Clip` : après `hook_keyword`, ajouter
  `files_expired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # fichiers supprimés (rétention)`
  et changer le commentaire de `plan_path` en `# clé du plan dans le stockage objet`.
- `Render` : commentaire sur `path` : `# clé du fichier dans le stockage objet` ; sur `created_at` :
  `# date du dernier rendu (mise à jour à chaque rendu : base de la rétention des fichiers du clip)`.

- [ ] **Étape 4 : migration** — `clipfactory/migrations/versions/b8e4d2f6a9c1_stockage_objet.py` :

```python
"""stockage objet : clés au lieu de chemins, marqueurs d'expiration

Revision ID: b8e4d2f6a9c1
Revises: a7d3b1c9e5f2
"""
import os

import sqlalchemy as sa
from alembic import op

revision = 'b8e4d2f6a9c1'
down_revision = 'a7d3b1c9e5f2'
branch_labels = None
depends_on = None

# chemin absolu …/videos/<n>/… → clé videos/<n>/… (les clés ne contiennent qu'une fois « videos/<n>/ »)
TO_KEY = r"regexp_replace({col}, '^.*/(videos/[0-9]+/.*)$', '\1')"


def upgrade() -> None:
    op.add_column('video', sa.Column('source_expired_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('clip', sa.Column('files_expired_at', sa.DateTime(timezone=True), nullable=True))
    op.execute(f"UPDATE render SET path = {TO_KEY.format(col='path')} WHERE path LIKE '/%'")
    op.execute(f"UPDATE clip SET plan_path = {TO_KEY.format(col='plan_path')} WHERE plan_path LIKE '/%'")


def downgrade() -> None:
    prefix = os.environ.get("CF_DATA_DIR", "/app/data").rstrip("/") + "/"
    op.execute(sa.text("UPDATE render SET path = :p || path WHERE path NOT LIKE '/%'").bindparams(p=prefix))
    op.execute(sa.text("UPDATE clip SET plan_path = :p || plan_path WHERE plan_path NOT LIKE '/%'").bindparams(p=prefix))
    op.drop_column('clip', 'files_expired_at')
    op.drop_column('video', 'source_expired_at')
```

Reprendre l'en-tête exact (docstring, `Create Date`) des migrations voisines si elles en ont un.

- [ ] **Étape 5 : lancer les tests**

`docker compose run --rm test pytest -q tests/db` — attendu : tout passe (`alembic check` ne voit aucun écart).

- [ ] **Étape 6 : commit**

```bash
git add clipfactory/db/models.py clipfactory/migrations/versions/b8e4d2f6a9c1_stockage_objet.py tests/db/test_migrations.py
git commit -m "feat(base): clés du stockage et marqueurs d'expiration"
```

---

### Tâche 4 : ingestion, transcription, sélection, métadonnées et ajustement sur le stockage

**Fichiers :**
- Modifier : `clipfactory/pipeline/ingest.py`, `clipfactory/pipeline/transcribe.py`, `clipfactory/pipeline/select.py`,
  `clipfactory/pipeline/metadata.py`, `clipfactory/pipeline/refine.py`
- Tests : `tests/pipeline/test_ingest.py`, `tests/pipeline/test_select.py`, `tests/pipeline/test_metadata.py`,
  `tests/pipeline/test_refine.py`, `tests/pipeline/test_transcribe_gpu.py`

**Interfaces :**
- Consomme : `workspace`, `storage.source_key/transcript_key/read_transcript/put_json`, `blobstore.exists/delete`,
  aides `put_json`, `put_test_video`.

- [ ] **Étape 1 : adapter les tests d'abord (ils échouent)**

Règle générale pour ces fichiers de test : toute écriture `video_dir(v.id) / "transcript.json"` devient
`put_json(transcript_key(v.id), {...})` ; toute vidéo créée sous `video_dir(v.id) / "source.mp4"` devient
`put_test_video(source_key(v.id), tmp_path, ...)` (mêmes arguments que `make_test_video`) ; toute vérification de
fichier sous `video_dir` devient une vérification dans le stockage (`store.exists(key)`, `store.get_bytes(key)`).
Les fixtures `data_dir` restent (elles incluent `store` ; `data_dir / "inbox"` reste l'inbox).

Tests à ajouter dans `tests/pipeline/test_ingest.py` :

```python
def test_local_ingest_publishes_source_and_leaves_no_local_copy(session, profile, data_dir, store):
    v = local_video(session, profile, make_test_video(data_dir / "inbox" / "talk.mp4"))
    run(session, v)
    assert store.exists(source_key(v.id))
    assert not (data_dir / "inbox" / "talk.mp4").exists()            # inbox vidée après l'envoi
    assert not (data_dir / "videos").exists()                         # plus rien de durable dans data/
    assert list(get_settings().work_dir.iterdir()) == []              # dossier de travail supprimé
    assert v.sha256 and v.duration_s


def test_retry_after_upload_uses_stored_source(session, profile, data_dir, store, tmp_path):
    # première tentative : source envoyée, fichier de l'inbox supprimé, puis échec avant la validation en base
    v = local_video(session, profile, data_dir / "inbox" / "parti.mp4")
    put_test_video(source_key(v.id), tmp_path)
    run(session, v)
    assert v.state != "failed" and v.duration_s


def test_duplicate_removes_uploaded_source(session, profile, data_dir, store):
    # même fichier ingéré deux fois : la seconde vidéo est un doublon, sa source n'est pas gardée dans le stockage
    a = local_video(session, profile, make_test_video(data_dir / "inbox" / "a.mp4"))
    run(session, a)
    b = local_video(session, profile, make_test_video(data_dir / "inbox" / "a2.mp4"))
    run(session, b)
    assert b.state == "duplicate" and b.duplicate_of == a.id and not store.exists(source_key(b.id))
```

(`make_test_video` produit des fichiers identiques pour les mêmes paramètres : c'est déjà la base des tests de doublon
existants ; sinon copier le fichier de `a` vers `a2.mp4` avant de l'ingérer.) Importer `source_key` depuis
`clipfactory.storage`, `put_test_video` depuis `tests.helpers`, `get_settings` depuis `clipfactory.settings`.
Les tests existants d'ingestion par URL (yt-dlp simulé) gardent leur forme ; ils vérifient désormais
`store.exists(source_key(v.id))` au lieu du fichier local.

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/pipeline/test_ingest.py tests/pipeline/test_select.py tests/pipeline/test_metadata.py tests/pipeline/test_refine.py`
Attendu : échecs (les étapes lisent encore `data/videos`).

- [ ] **Étape 3 : `ingest.py`**

Remplacer les imports `os`, `shutil`, `tempfile` (s'ils ne servent plus) et
`from clipfactory.storage import atomic_path, video_dir` par
`from clipfactory import blobstore`, `from clipfactory.storage import source_key`,
`from clipfactory.workspace import workspace`. Remplacer la fonction `ingest` par :

```python
def ingest(s: Session, task: Task) -> None:
    video = s.get(Video, task.video_id)
    video.state = VideoState.PROCESSING
    key = source_key(video.id)
    inbox_file = None
    with workspace(task) as ws:
        if video.url:
            try:
                path, info = download(video.url, ws.dir)
            except yt_dlp.utils.DownloadError as e:
                if is_permanent_download_error(str(e)):
                    raise PermanentError(str(e)) from e
                raise
            video.title = info.get("title") or video.title
            video.channel = info.get("channel") or info.get("uploader")
        else:
            src = Path(video.source_path)
            inbox = (get_settings().data_dir / "inbox").resolve()
            if src.exists() and src.resolve().is_relative_to(inbox):
                path = inbox_file = src
            elif blobstore.exists(key):   # reprise : la source a déjà été envoyée et l'inbox vidée
                path = ws.fetch(key)
            else:
                raise PermanentError(f"fichier introuvable dans data/inbox : {src}")
            video.title = video.title or src.stem

        digest = sha256_file(path)
        original = s.scalar(select(Video).where(Video.sha256 == digest, Video.id != video.id))
        if original is not None and original.state == VideoState.FAILED:
            # l'original a échoué : la nouvelle vidéo reprend son empreinte au lieu d'être un doublon
            original.sha256 = None
            s.flush()
            original = None
        if original is not None:
            video.state = VideoState.DUPLICATE
            video.duplicate_of = original.id
            blobstore.delete(key)         # envoyée par une tentative précédente
            return
        try:
            info = probe(path)
        except subprocess.CalledProcessError as e:
            raise PermanentError(f"fichier vidéo illisible : {e}") from e
        ws.publish(path, key, "video/mp4")
    video.sha256 = digest
    video.width, video.height = info.width, info.height
    video.fps, video.fps_str, video.duration_s = info.fps, info.fps_str, info.duration
    if inbox_file is not None:
        inbox_file.unlink(missing_ok=True)
```

Garder exactement les lignes qui suivaient l'ancien `video.fps, …` (s'il y en a après la ligne 100, les reporter
après `video.fps, video.fps_str, video.duration_s = …` et avant la suppression de l'inbox). Mettre à jour la
docstring du module : « … fichier de data/inbox, supprimé après l'envoi de la source dans le stockage … ».

- [ ] **Étape 4 : `transcribe.py`**

Imports : `from clipfactory.storage import put_json, source_key, transcript_key` et
`from clipfactory.workspace import workspace`. Dans `transcribe` :

```python
    with workspace(task) as ws:
        # l'audio est décodé par ffmpeg : l'API fichier de faster-whisper casse avec la version de PyAV installée
        audio = read_audio(ws.fetch(source_key(video.id)))
```

et remplacer la ligne `atomic_write_text(...)` par
`put_json(transcript_key(video.id), json.dumps(data, ensure_ascii=False))`.

- [ ] **Étape 5 : `select.py` et `metadata.py`**

`select.py:128` : `transcript = read_transcript(video.id)` ; `metadata.py:96` :
`words = read_transcript(video.id)["words"]`. Remplacer les imports `from clipfactory.storage import video_dir` par
`from clipfactory.storage import read_transcript` et retirer l'import de `load_transcript` s'il ne sert plus.

- [ ] **Étape 6 : `refine.py`**

Imports : `from clipfactory.storage import read_transcript, source_key`, `from clipfactory.workspace import workspace`.
`words = read_transcript(video.id)["words"]` ; remplacer le bloc `src = …` → `end = quietest_time(…)` par :

```python
    with workspace(task) as ws:
        src = ws.fetch(source_key(video.id))
        start = quietest_time(read_audio(src, a0, max(a0, a1) + 0.05, SR), SR, a0, a0, a1, fps,
                              fallback=math.floor(words[i0]["s"] * fps) / fps)
        end = quietest_time(read_audio(src, b0, max(b0, b1) + 0.05, SR), SR, b0, b0, b1, fps,
                            fallback=math.ceil(words[i1]["e"] * fps) / fps)
```

- [ ] **Étape 7 : lancer les tests**

`docker compose run --rm test pytest -q tests/pipeline/test_ingest.py tests/pipeline/test_select.py tests/pipeline/test_metadata.py tests/pipeline/test_refine.py`
puis `docker compose --profile tools run --rm test-gpu pytest -q -m gpu tests/pipeline/test_transcribe_gpu.py`
(adapter ce test GPU de la même façon : source dans le stockage, transcription lue par `read_transcript`).
Attendu : tout passe.

- [ ] **Étape 8 : commit**

```bash
git add clipfactory/pipeline/ingest.py clipfactory/pipeline/transcribe.py clipfactory/pipeline/select.py \
  clipfactory/pipeline/metadata.py clipfactory/pipeline/refine.py tests/pipeline
git commit -m "feat(pipeline): ingestion à ajustement via le stockage objet"
```

---

### Tâche 5 : analyse, rendu et contrôle qualité sur le stockage

**Fichiers :**
- Modifier : `clipfactory/pipeline/analyze/handler.py`, `clipfactory/pipeline/render/handler.py`,
  `clipfactory/pipeline/render/prepare.py`, `clipfactory/pipeline/qa.py`
- Tests : `tests/pipeline/analyze/test_plan.py`, `tests/pipeline/render/test_render.py`,
  `tests/pipeline/render/test_render_montage.py`, `tests/pipeline/render/test_prepare.py`, `tests/pipeline/test_qa.py`,
  `tests/e2e/test_pipeline_gpu.py`, `tests/reference/test_reference_gpu.py`, `tests/pipeline/analyze/test_detect_gpu.py`

**Interfaces :**
- Consomme : tâches 2 et 3.
- Produit : `video_speakers(video_id, source: Path, detector, aw, ah, p)`,
  `video_cam_box(video, source: Path, start, end, models_dir)`, `_fetch_assets(ws, montage, video_id, clip_id) ->
  dict[str, Path]`, `_montage_layers(montage, assets: dict[str, Path], t0, fps_str)` ; après un rendu,
  `Render.path` = `render_key(…)`, `Render.created_at` = maintenant ; le contrôle qualité publie `qa_key(…)`.

- [ ] **Étape 1 : adapter les tests d'abord (ils échouent)**

Même règle qu'à la tâche 4 (source, transcription et plan dans le stockage ; `put_json(plan_key(v, c),
plan.model_dump_json())` puis `clip.plan_path = plan_key(v, c)` ; fichiers importés : `store.put_file(asset_key(…),
path)`). Les tests `video_cam_box` de `test_plan.py` passent la source en 2ᵉ argument :
`handler.video_cam_box(v, Path("source.mp4"), 0, 10, tmp_path)`. Ajouter dans `tests/pipeline/render/test_render.py` :

```python
def test_render_publishes_files_and_records_key(...):   # mêmes fixtures que le test de rendu existant
    ...  # rendu d'un clip analysé (reprendre la mise en place du test existant)
    row = session.query(Render).one()
    assert row.path == render_key(v.id, c.id, "classic")
    assert store.exists(row.path) and store.exists(subs_key(v.id, c.id, "classic"))
    assert not store.exists(debug_key(v.id, c.id, "classic"))          # CF_DEBUG_VIDEOS=false par défaut
    assert list(get_settings().work_dir.iterdir()) == []
    first = row.created_at
    ...  # relancer le même rendu
    assert row.created_at > first                                       # date du dernier rendu


def test_render_with_debug_videos(..., monkeypatch):
    monkeypatch.setenv("CF_DEBUG_VIDEOS", "true")
    get_settings.cache_clear()
    ...  # rendu
    assert store.exists(debug_key(v.id, c.id, "classic"))


def test_render_refuses_expired_source(...):
    v.source_expired_at = utcnow()
    with pytest.raises(PermanentError, match="source supprimée"):
        render(session, enqueue(session, TaskKind.RENDER, clip_id=c.id))
```

Les `...` désignent la mise en place déjà écrite dans le test de rendu existant du fichier : la factoriser dans une
fonction locale `_rendered_clip(session, profile, tmp_path)` réutilisée par ces trois tests. Dans
`tests/pipeline/test_qa.py`, vérifier `store.exists(qa_key(v.id, c.id))` après `qa(...)` à la place du fichier local.
Dans `tests/pipeline/render/test_render_montage.py`, un montage qui cite un fichier importé absent du stockage lève
toujours `PermanentError("fichier importé introuvable : …")`.

`tests/e2e/test_pipeline_gpu.py` : `TranscriptAwareBrain` lit la transcription par `read_transcript(video_id)` (lui
passer l'id de la vidéo au lieu de `data_dir`) ; les vérifications de fichiers sous `clip_dir` deviennent des
vérifications dans le stockage ; ajouter à la fin :

```python
    assert not (data_dir / "videos").exists()                             # rien de durable hors du stockage
    assert not (data_dir / "inbox" / "fr_short.mp4").exists()
    assert list(get_settings().work_dir.iterdir()) == []
```

`tests/reference/test_reference_gpu.py` et `tests/pipeline/analyze/test_detect_gpu.py` : n'adapter que ce qui lit
`video_dir`/`clip_dir` (même règle).

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/pipeline/analyze/test_plan.py tests/pipeline/render tests/pipeline/test_qa.py`
Attendu : échecs.

- [ ] **Étape 3 : `analyze/handler.py`**

Imports : retirer `atomic_path, atomic_write_text, clip_dir, video_dir` ; ajouter `import io`,
`from clipfactory import blobstore`, `from clipfactory.storage import plan_key, put_json, source_key, speakers_key`,
`from clipfactory.workspace import workspace`. Remplacer `video_speakers`, `video_cam_box` et la fin d'`analyze` :

```python
def video_speakers(video_id: int, source: Path, detector, aw: int, ah: int, p: FramingParams) -> np.ndarray:
    """Empreintes des orateurs de la vidéo, calculées une fois (vidéo entière échantillonnée) puis réutilisées
    par tous ses clips."""
    try:
        return np.load(io.BytesIO(blobstore.get_bytes(speakers_key(video_id))))
    except blobstore.StorageNotFound:
        pass
    rate = f"1/{p.speaker_step_s:g}" if p.speaker_step_s >= 1 else f"{1 / p.speaker_step_s:g}"
    feats = [detector.face_feats(f) for f in iter_frames(source, None, None, aw, ah, rate)]
    refs = speaker_refs(feats, p.speaker_min_share, p.speaker_sim)
    buf = io.BytesIO()
    np.save(buf, refs)
    blobstore.put_bytes(speakers_key(video_id), buf.getvalue(), "application/octet-stream")
    return refs


def video_cam_box(video: Video, source: Path, start: float, end: float, models_dir: Path) -> list[int] | None:
    """(docstring inchangée)"""
    if video.cam_box is None and video.profile.template.config.get("layout") == "camsplit":
        found = detect_cam_box(source, start, end, video.width, video.height, models_dir)
        video.cam_box = found or []
    return video.cam_box or None
```

Dans `analyze`, à partir de `frames = read_frames(...)` :

```python
    with workspace(task) as ws:
        src = ws.fetch(source_key(video.id))
        frames = read_frames(src, start, end, aw, ah, video.fps_str)
        if len(frames) == 0:
            raise PermanentError("aucune image dans la plage du clip")
        detector = _detector(settings.data_dir / "models")
        dets = detector.detect(frames)
        speakers = video_speakers(video.id, src, detector, aw, ah, p)
        cam_box = video_cam_box(video, src, start, end, settings.data_dir / "models")
        plan = build_plan(frames, dets, detect_shots(frames), _ocr(), p, src_w=video.width, src_h=video.height,
                          fps=video.fps, fps_str=video.fps_str, start=start, end=end, speakers=speakers,
                          cam_box=cam_box)
    key = plan_key(video.id, clip.id)
    put_json(key, plan.model_dump_json())
    clip.plan_path, clip.plan_version = key, PLAN_VERSION
```

(les modèles de détection restent dans `data/models` : ce ne sont pas des données d'utilisateur.)

- [ ] **Étape 4 : `render/prepare.py`**

Import `from clipfactory.storage import read_plan, read_transcript` (retirer `video_dir`, `Path` et `load_transcript`
s'ils ne servent plus). Début de `prepare` :

```python
    plan = read_plan(clip)
    if plan is None:
        raise NeedsAnalysis("clip pas encore analysé")
```

et `all_words = read_transcript(clip.video_id)["words"]`.

- [ ] **Étape 5 : `render/handler.py`**

Imports : retirer `assets_dir, atomic_path, atomic_write_text, clip_dir, video_dir` et `ExitStack` ; ajouter
`from collections.abc import Callable` (si utile), `from clipfactory import blobstore`,
`from clipfactory.queue import utcnow`,
`from clipfactory.storage import asset_key, debug_key, render_key, source_key, subs_key`,
`from clipfactory.workspace import Workspace, workspace`. Remplacer `_montage_layers` et `render` :

```python
def _fetch_assets(ws: Workspace, montage: Montage | None, video_id: int, clip_id: int) -> dict[str, Path]:
    """Copies locales des fichiers importés cités par le montage."""
    if montage is None:
        return {}
    out = {}
    for name in sorted({it.asset for it in [*montage.broll, *montage.music]}):
        try:
            out[name] = ws.fetch(asset_key(video_id, clip_id, name))
        except blobstore.StorageNotFound as e:
            raise PermanentError(f"fichier importé introuvable : {name}") from e
    return out


def _montage_layers(montage: Montage | None, assets: dict[str, Path], t0: float,
                    fps_str: str) -> tuple[list[BrollLayer], list[AudioLayer]]:
    """Calques du montage (B-roll, musiques, son du B-roll), en temps relatifs au début du clip."""
    if montage is None:
        return [], []
    broll = [BrollLayer(assets[b.asset], b.start - t0, b.end - t0, b.fit, b.offset, fps_str) for b in montage.broll]
    layers = [AudioLayer(assets[m.asset], m.start - t0, m.end - t0, m.offset, m.volume, True) for m in montage.music]
    # son du B-roll : seulement s'il a une piste audio (une image ou une vidéo muette n'en a pas)
    layers += [AudioLayer(assets[b.asset], b.start - t0, b.end - t0, b.offset, 1.0, False)
               for b in montage.broll if b.sound and has_audio(assets[b.asset])]
    return broll, layers


def render(s: Session, task: Task) -> None:
    settings = get_settings()
    clip = s.get(Clip, task.clip_id)
    video = clip.video
    if video.source_expired_at is not None or not blobstore.exists(source_key(video.id)):
        raise PermanentError("vidéo source supprimée (rétention) : impossible de refaire le rendu")
    name = task.payload.get("template") or video.profile.template.name
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", name):
        raise PermanentError(f"nom de modèle de style invalide: {name}")
    tpl_row = s.scalar(select(Template).where(Template.name == name))
    if tpl_row is None:
        raise PermanentError(f"modèle de style inconnu : {name}")
    montage, _ = get_montage(s, clip.id)
    try:
        inp = prepare(s, clip, name, montage)
    except NeedsAnalysis as e:
        raise PermanentError("bornes non analysées : relancer l'analyse") from e
    if montage is not None:
        name = inp.template_name
        tpl_row = s.scalar(select(Template).where(Template.name == name))
    plan, tpl, face_frac, band, hook = inp.plan, inp.tpl, inp.face_frac, inp.band, inp.hook
    key = render_key(video.id, clip.id, name)
    with workspace(task) as ws:
        src = ws.fetch(source_key(video.id))
        broll, layers = _montage_layers(montage, _fetch_assets(ws, montage, video.id, clip.id), plan.start,
                                        plan.fps_str)
        ass_path = ws.path(f"subs-{name}.ass")
        ass_path.write_text(inp.ass, encoding="utf-8")
        sfx_path = None
        if hook and tpl.hook.sfx:
            sfx_path = ws.path(f"sfx-{name}.wav")
            write_wav(sfx_path, build_sfx(plan.end - plan.start, hook.switches, hook.end, tpl.hook,
                                          settings.assets_dir / "sfx", seed=int(round(plan.start * 1000))))
        dst = ws.path(f"{name}.mp4")
        dbg = ws.path(f"debug-{name}.mp4") if settings.debug_videos else None
        render_clip(src, plan, ass_path, dst, settings.encoder, face_frac, grade=tpl.grade, band=band,
                    debug_dst=dbg, title_zone=title_zone(inp.title, tpl, band),
                    sfx_path=sfx_path, broll=broll, audio_layers=layers,
                    voice_volume=montage.voice_volume if montage else 1.0, cam=inp.cam)
        duration, size = probe(dst).duration, dst.stat().st_size
        ws.publish(dst, key, "video/mp4")
        ws.publish(ass_path, subs_key(video.id, clip.id, name), "text/plain")
        if dbg is not None and dbg.exists():
            ws.publish(dbg, debug_key(video.id, clip.id, name), "video/mp4")
    row = s.scalar(select(Render).where(Render.clip_id == clip.id, Render.template_id == tpl_row.id))
    row = row or Render(clip_id=clip.id, template_id=tpl_row.id)
    row.path, row.duration_s, row.size_bytes, row.created_at = key, duration, size, utcnow()
    s.add(row)
    s.flush()
```

Vérifier dans `render/encode.py` que `render_clip` écrit bien `dst` (et `debug_dst` quand il est donné) sans exiger
un nom temporaire particulier : l'ancien code lui passait des chemins `atomic_path` en `.tmp.mp4`, le nouveau des
chemins du dossier de travail en `.mp4`.

- [ ] **Étape 6 : `qa.py`**

Imports : `from clipfactory import blobstore`, `from clipfactory.storage import qa_key, read_transcript, source_key`,
`from clipfactory.workspace import workspace` (retirer `clip_dir, video_dir` et `load_transcript` si inutilisé).
Dans `qa`, à partir de `out = Path(render_row.path)` jusqu'à `contact_sheet(...)` inclus, envelopper dans
`with workspace(task) as ws:` avec :

```python
    with workspace(task) as ws:
        try:
            out = ws.fetch(render_row.path)
        except blobstore.StorageNotFound as e:
            raise PermanentError("fichier du rendu introuvable dans le stockage") from e
        info = probe(out)
        expected = words_between(read_transcript(video.id)["words"], start, end)
        ...                                   # inchangé
        if expected:
            source = ws.fetch(source_key(video.id))
            ...                               # inchangé
        ...                                   # inchangé jusqu'à evaluate(...) et report["details"].update(...)
        sheet = ws.path("qa.png")
        contact_sheet(out, sheet)
        ws.publish(sheet, qa_key(video.id, clip.id), "image/png")
```

(le reste de la fonction, après la planche, est inchangé et reste hors du bloc).

- [ ] **Étape 7 : lancer les tests**

`docker compose run --rm test pytest -q tests/pipeline`
puis `docker compose --profile tools run --rm test-gpu pytest -q -m gpu tests/e2e tests/pipeline/analyze/test_detect_gpu.py`
(le bout en bout GPU est long : jusqu'à 30 min). Attendu : tout passe.

- [ ] **Étape 8 : commit**

```bash
git add clipfactory/pipeline tests/pipeline tests/e2e tests/reference
git commit -m "feat(pipeline): analyse, rendu et contrôle qualité via le stockage objet"
```

---

### Tâche 6 : conservation 30 j / 90 j

**Fichiers :**
- Modifier : `clipfactory/pipeline/cleanup.py`, `tests/pipeline/test_cleanup.py`

**Interfaces :**
- Consomme : `Video.source_expired_at`, `Clip.files_expired_at`, `Render.created_at` (tâche 3), clés (tâche 2).
- Produit : `cleanup` remplit `task.payload["sources_deleted"]` et `task.payload["clips_expired"]`.

- [ ] **Étape 1 : réécrire les tests (ils échouent)** — `tests/pipeline/test_cleanup.py` :

```python
from datetime import timedelta

from clipfactory.db.models import Clip, Moment, Render, Task, TaskKind, Template, Video
from clipfactory.pipeline.cleanup import cleanup, ensure_daily_cleanup
from clipfactory.queue import enqueue, utcnow
from clipfactory.storage import clip_prefix, plan_key, render_key, source_key, speakers_key, transcript_key


def make_video(session, profile, store, age_days):
    v = Video(profile_id=profile.id, created_at=utcnow() - timedelta(days=age_days))
    session.add(v)
    session.flush()
    for key in (source_key(v.id), transcript_key(v.id), speakers_key(v.id)):
        store.put_bytes(key, b"x")
    return v


def make_clip(session, video, store, render_age_days=None):
    m = Moment(video_id=video.id, start_s=0, end_s=5, score=8, hook="h", reason="", title_idea="t", flags=[],
               selected=True, prompt_version="v")
    c = Clip(video_id=video.id, moment=m, start_s=0, end_s=5, state="to_review", plan_path=plan_key(video.id, 0))
    session.add(c)
    session.flush()
    c.plan_path = plan_key(video.id, c.id)
    store.put_bytes(c.plan_path, b"{}")
    if render_age_days is not None:
        tpl = session.query(Template).filter_by(name="classic").one()
        key = render_key(video.id, c.id, "classic")
        store.put_bytes(key, b"mp4")
        session.add(Render(clip_id=c.id, template_id=tpl.id, path=key, duration_s=5, size_bytes=3,
                           created_at=utcnow() - timedelta(days=render_age_days)))
    session.flush()
    return c


def test_sources_expire_after_30_days_unless_busy(session, profile, store):
    old, recent, busy = (make_video(session, profile, store, d) for d in (31, 29, 31))
    enqueue(session, TaskKind.RENDER, video_id=busy.id)
    task = enqueue(session, TaskKind.CLEANUP)
    cleanup(session, task)
    assert not store.exists(source_key(old.id)) and not store.exists(transcript_key(old.id))
    assert not store.exists(speakers_key(old.id)) and old.source_expired_at is not None
    assert store.exists(source_key(recent.id)) and recent.source_expired_at is None
    assert store.exists(source_key(busy.id)) and busy.source_expired_at is None
    assert task.payload["sources_deleted"] == 1


def test_clip_files_expire_90_days_after_last_render(session, profile, store):
    v = make_video(session, profile, store, 200)
    stale = make_clip(session, v, store, render_age_days=91)
    fresh = make_clip(session, v, store, render_age_days=10)
    never = make_clip(session, v, store)                      # jamais rendu : compté depuis l'ajout de la vidéo
    task = enqueue(session, TaskKind.CLEANUP)
    cleanup(session, task)
    assert list(store.list_keys(clip_prefix(v.id, stale.id))) == [] and stale.files_expired_at is not None
    assert list(store.list_keys(clip_prefix(v.id, never.id))) == [] and never.files_expired_at is not None
    assert store.exists(fresh.plan_path) and fresh.files_expired_at is None
    assert session.get(Clip, stale.id) is not None            # la fiche du clip reste
    assert task.payload["clips_expired"] == 2


def test_cleanup_is_idempotent(session, profile, store):
    make_video(session, profile, store, 40)
    cleanup(session, enqueue(session, TaskKind.CLEANUP))
    task = enqueue(session, TaskKind.CLEANUP)
    cleanup(session, task)
    assert task.payload["sources_deleted"] == 0


def test_daily_cleanup_is_scheduled_once_per_day(session):
    now = utcnow()
    assert ensure_daily_cleanup(session, now) is True
    assert ensure_daily_cleanup(session, now + timedelta(hours=5)) is False
    assert session.query(Task).filter_by(kind="cleanup").count() == 1
```

(le modèle `classic` vient de la fixture `profile`.)

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/pipeline/test_cleanup.py` — attendu : échecs.

- [ ] **Étape 3 : `cleanup.py`**

Docstring : `"""Rétention : source, transcription et orateurs d'une vidéo supprimés après CF_SOURCE_RETENTION_DAYS ;
fichiers d'un clip après CF_CLIP_RETENTION_DAYS sans nouveau rendu. Les fiches (clips, textes, montages) restent."""`
Imports : ajouter `Render` aux modèles, `from clipfactory import blobstore`,
`from clipfactory.storage import clip_prefix, source_key, speakers_key, transcript_key` (retirer `video_dir`).
Remplacer `cleanup` :

```python
def cleanup(s: Session, task: Task) -> None:
    settings, now = get_settings(), utcnow()
    sources = 0
    old_videos = select(Video).where(Video.source_expired_at.is_(None),
                                     Video.created_at < now - timedelta(days=settings.source_retention_days))
    for video in s.scalars(old_videos):
        if has_open_tasks(s, video.id):
            continue
        for key in (source_key(video.id), transcript_key(video.id), speakers_key(video.id)):
            blobstore.delete(key)
        video.source_expired_at = now
        sources += 1
    last_render = (select(Render.clip_id, func.max(Render.created_at).label("at"))
                   .group_by(Render.clip_id).subquery())
    stale_clips = (select(Clip).join(Video, Clip.video_id == Video.id)
                   .outerjoin(last_render, last_render.c.clip_id == Clip.id)
                   .where(Clip.files_expired_at.is_(None),
                          func.coalesce(last_render.c.at, Video.created_at)
                          < now - timedelta(days=settings.clip_retention_days)))
    clips = 0
    for clip in s.scalars(stale_clips):
        if has_open_tasks(s, clip.video_id):
            continue
        blobstore.delete_prefix(clip_prefix(clip.video_id, clip.id))
        clip.files_expired_at = now
        clips += 1
    task.payload = {**task.payload, "sources_deleted": sources, "clips_expired": clips}
```

- [ ] **Étape 4 : lancer les tests**

`docker compose run --rm test pytest -q tests/pipeline/test_cleanup.py` — attendu : tout passe.

- [ ] **Étape 5 : commit**

```bash
git add clipfactory/pipeline/cleanup.py tests/pipeline/test_cleanup.py
git commit -m "feat(stockage): conservation des sources 30 j et des clips 90 j"
```

---

### Tâche 7 : API — liens signés, expiration, erreurs du stockage

**Fichiers :**
- Créer : `clipfactory/api/files.py`
- Modifier : `clipfactory/api/app.py`, `clipfactory/api/me.py`, `clipfactory/api/editor.py`, `clipfactory/storage.py`
  (suppression des anciennes fonctions), `tests/api/conftest.py`, `tests/api/test_access.py`, `tests/api/test_api.py`,
  `tests/api/test_me.py`, `tests/api/test_editor_api.py`, `tests/test_storage.py`

**Interfaces :**
- Consomme : tâches 1 à 3, 5.
- Produit : `signed_redirect(key, missing, *, download_name=None, content_type=None) -> RedirectResponse` ;
  `/clips/{id}/render?download=1` ; `/me/clips/{id}` renvoie `expired: bool` ; `/clips/{id}/editor` répond 410
  `Clip expiré` si les fichiers du clip ont expiré ; `editor_data.source_available` faux si la source a expiré.

- [ ] **Étape 1 : aide de test** — dans `tests/api/conftest.py`, ajouter :

```python
def follow_signed(r, content: bytes | None = None, attachment: str | None = None):
    """Réponse 307 vers un lien signé du stockage : vérifie que le lien s'ouvre (et son contenu, son nom)."""
    import httpx
    assert r.status_code == 307, r.text
    location = r.headers["location"]
    assert location.startswith(get_settings().s3_public_endpoint)
    got = httpx.get(location)
    assert got.status_code == 200, got.text
    if content is not None:
        assert got.content == content
    if attachment is not None:
        assert got.headers["content-disposition"] == f'attachment; filename="{attachment}"'
    return got
```

- [ ] **Étape 2 : adapter les tests (ils échouent)**

`tests/api/test_access.py`, fixture `owned` : la source et le rendu vont dans le stockage —

```python
        put_test_video(source_key(v.id), tmp_path, seconds=8, size="640x360")
        put_json(transcript_key(v.id), {"words": []})
        ...
        key = render_key(v.id, c.id, "classic")
        local = put_test_video(key, tmp_path, seconds=2)
        s.add(Render(clip_id=c.id, template_id=tpl.id, path=key, duration_s=2, size_bytes=local.stat().st_size))
```

(ajouter `tmp_path` aux paramètres de la fixture ; mêmes imports qu'aux tâches précédentes). Dans
`test_owner_routes_write_and_files`, `qa.png` et `deja.png` sont écrits par `store.put_bytes(qa_key(...), _png())`
et `store.put_bytes(asset_key(..., "deja.png"), _png())` (ajouter `store` aux paramètres). Les codes attendus du
propriétaire deviennent `307` pour les routes de fichier (`/clips/{clip}/render`, `/videos/{video}/source`,
`qa.png`, `thumb.jpg`, `assets/deja.png`) : `OWNER_GETS` devient une liste de couples (chemin, code) et les appels
passent `follow_redirects=False`. `test_admin_token_opens_admin_and_owner_routes` attend `307` pour le rendu.

Nouveaux tests dans `tests/api/test_access.py` :

```python
def test_file_routes_redirect_to_working_signed_links(client, owned, store):
    login(client, "proprio@ex.fr")
    clip, video = owned["clip"], owned["video"]
    r = client.get(f"/clips/{clip}/render?template=classic", follow_redirects=False)
    assert follow_signed(r).headers["content-type"] == "video/mp4"
    r = client.get(f"/clips/{clip}/render?template=classic&download=1", follow_redirects=False)
    follow_signed(r, attachment=f"clipy-clip-{clip}.mp4")
    follow_signed(client.get(f"/videos/{video}/source", follow_redirects=False))
    thumb = follow_signed(client.get(f"/clips/{clip}/thumb.jpg", follow_redirects=False))
    assert thumb.headers["content-type"] == "image/jpeg" and thumb.content[:2] == b"\xff\xd8"


def test_missing_file_is_404(client, owned, store):
    login(client, "proprio@ex.fr")
    store.delete(render_key(owned["video"], owned["clip"], "classic"))
    assert client.get(f"/clips/{owned['clip']}/render", follow_redirects=False).status_code == 404
    assert client.get(f"/clips/{owned['clip']}/qa.png", follow_redirects=False).status_code == 404


def test_expired_clip_and_source(client, owned, sf):
    from clipfactory.queue import utcnow
    login(client, "proprio@ex.fr")
    with sf() as s:
        s.get(Video, owned["video"]).source_expired_at = utcnow()
        s.commit()
    r = client.get(f"/videos/{owned['video']}/source", follow_redirects=False)
    assert r.status_code == 404 and r.json()["detail"] == "Source expirée : retouche impossible"
    assert client.get(f"/clips/{owned['clip']}/editor").json()["source_available"] is False
    with sf() as s:
        s.get(Clip, owned["clip"]).files_expired_at = utcnow()
        s.commit()
    r = client.get(f"/clips/{owned['clip']}/render", follow_redirects=False)
    assert r.status_code == 404 and r.json()["detail"] == "Clip expiré"
    assert client.get(f"/clips/{owned['clip']}/editor").status_code == 410
    me = client.get(f"/me/clips/{owned['clip']}").json()
    assert me["expired"] is True and me["render_url"] is None and me["has_render"] is False


def test_storage_down_is_503(client, owned, monkeypatch):
    login(client, "proprio@ex.fr")
    monkeypatch.setenv("CF_S3_ENDPOINT", "http://127.0.0.1:1")
    get_settings.cache_clear()
    r = client.get(f"/clips/{owned['clip']}/render", follow_redirects=False)
    assert r.status_code == 503 and r.json()["detail"] == "Stockage indisponible, réessaie dans un instant"


def test_upload_goes_to_storage(client, owned, store):
    login(client, "proprio@ex.fr")
    assert client.put(f"/clips/{owned['clip']}/assets/mon image.png", content=_png()).status_code == 200
    assert store.exists(asset_key(owned["video"], owned["clip"], "mon_image.png"))
    assert "mon_image.png" in client.get(f"/clips/{owned['clip']}/editor").json()["assets"]
```

(importer `get_settings`, `Clip`, `Video`, les clés, `follow_signed`, `put_json`, `put_test_video`.)
`tests/api/test_me.py`, `tests/api/test_api.py`, `tests/api/test_editor_api.py` : même règle (fichiers dans le
stockage, `follow_redirects=False` et `follow_signed` pour les routes de fichier, `/landing/clips/{id}/video` →
307). Le test de la miniature régénérée après un nouveau rendu compare désormais l'objet `thumb_key` avant/après un
nouvel envoi du rendu (`store.put_file(render_key(...), autre_video)`).

- [ ] **Étape 3 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/api` — attendu : échecs (routes en `FileResponse`).

- [ ] **Étape 4 : `clipfactory/api/files.py`**

```python
"""Fichiers servis par le stockage objet : l'API vérifie les droits, puis redirige vers un lien signé."""
from fastapi import HTTPException
from fastapi.responses import RedirectResponse

from clipfactory import blobstore


def signed_redirect(key: str, missing: str, *, download_name: str | None = None,
                    content_type: str | None = None) -> RedirectResponse:
    """307 vers un lien signé de `key` ; 404 `missing` si l'objet n'existe pas."""
    if not blobstore.exists(key):
        raise HTTPException(404, missing)
    return RedirectResponse(blobstore.signed_url(key, download_name=download_name, content_type=content_type),
                            status_code=307)
```

- [ ] **Étape 5 : `app.py`**

- Imports : retirer `FileResponse`, `clip_dir, video_dir` ; ajouter `from fastapi.responses import JSONResponse,
  RedirectResponse`, `from clipfactory import blobstore`, `from clipfactory.api.files import signed_redirect`,
  `from clipfactory.storage import qa_key, source_key`.
- Après la création de `app`, ajouter :

```python
@app.exception_handler(blobstore.StorageUnavailable)
async def storage_unavailable(request, exc) -> JSONResponse:
    return JSONResponse({"detail": "Stockage indisponible, réessaie dans un instant"}, status_code=503)


@app.exception_handler(blobstore.StorageNotFound)
async def storage_not_found(request, exc) -> JSONResponse:
    return JSONResponse({"detail": "fichier introuvable"}, status_code=404)
```

- `clip_render` :

```python
@app.get("/clips/{clip_id}/render")
def clip_render(clip_id: int, request: Request, s: SessionDep, template: str | None = None,
                download: bool = False) -> RedirectResponse:
    c = owned_clip(request, s, clip_id)
    if c.files_expired_at is not None:
        raise HTTPException(404, "Clip expiré")
    name = template or c.video.profile.template.name
    row = s.scalar(select(Render).join(Template, Render.template_id == Template.id)
                   .where(Render.clip_id == c.id, Template.name == name))
    if row is None:
        raise HTTPException(404, "rendu introuvable")
    slug = get_settings().product_slug
    return signed_redirect(row.path, "rendu introuvable", content_type="video/mp4",
                           download_name=f"{slug}-clip-{c.id}.mp4" if download else None)
```

- `clip_qa_sheet` : `return signed_redirect(qa_key(c.video_id, c.id), "planche de contrôle introuvable",
  content_type="image/png")` (type de retour `RedirectResponse`).
- `rerender` : la condition devient
  `if c.video.source_expired_at is not None or not blobstore.exists(source_key(c.video_id)):`.

- [ ] **Étape 6 : `me.py`**

- Imports : retirer `os`, `FileResponse`, `clip_dir` ; ajouter `from fastapi.responses import RedirectResponse`,
  `from clipfactory import blobstore`, `from clipfactory.api.files import signed_redirect`,
  `from clipfactory.storage import thumb_key`.
- `current_render` : dernière ligne `return name, row if row is not None and clip.files_expired_at is None else None`
  et docstring « … et sa ligne, si ses fichiers n'ont pas expiré ».
- `my_clip` : ajouter `"expired": clip.files_expired_at is not None,` au dictionnaire.
- `thumbnail` :

```python
@router.get("/clips/{clip_id}/thumb.jpg")
def thumbnail(clip_id: int, request: Request, s: SessionDep) -> RedirectResponse:
    clip = owned_clip(request, s, clip_id)
    _, row = current_render(s, clip)
    rendered = blobstore.stat(row.path) if row is not None else None
    if rendered is None:
        raise HTTPException(404, "pas encore de rendu")
    key = thumb_key(clip.video_id, clip.id)
    thumb = blobstore.stat(key)
    if thumb is None or thumb.last_modified < rendered.last_modified:
        _make_thumb(row.path, key)
    return signed_redirect(key, "miniature indisponible", content_type="image/jpeg")


def _make_thumb(render_key: str, key: str) -> None:
    """Image à 1 s du rendu (rendu plus court : première image) ; ffmpeg lit seulement le début du fichier par un
    lien signé interne, sans le télécharger en entier."""
    src = blobstore.signed_url(render_key, internal=True)
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / "thumb.jpg"
        for seek in (["-ss", "1"], []):
            done = subprocess.run(["ffmpeg", "-v", "error", "-y", *seek, "-i", src, "-frames:v", "1",
                                   "-vf", "scale=480:-2", str(tmp)], capture_output=True)
            if done.returncode == 0 and tmp.exists() and tmp.stat().st_size:
                blobstore.put_file(key, tmp, "image/jpeg")
                return
    raise HTTPException(404, "miniature indisponible")
```

- `landing_video` : `return signed_redirect(row.path, "clip introuvable", content_type="video/mp4")` (type
  `RedirectResponse`).

- [ ] **Étape 7 : `editor.py`**

- Imports : retirer `assets_dir, video_dir`, `load_transcript`, `ClipPlan` s'il ne sert plus, `FileResponse` reste
  pour `/fonts` ; ajouter `from fastapi.responses import RedirectResponse`, `from clipfactory import blobstore`,
  `from clipfactory.api.files import signed_redirect`,
  `from clipfactory.storage import asset_key, assets_prefix, read_plan, read_transcript, source_key`.
- Remplacer `source` et `source_duration` par :

```python
    def source_available(clip: Clip) -> bool:
        return clip.video.source_expired_at is None and blobstore.exists(source_key(clip.video_id))

    def asset_names(clip: Clip) -> list[str]:
        return sorted(k.rsplit("/", 1)[1] for k in blobstore.list_keys(assets_prefix(clip.video_id, clip.id)))
```

  (la durée de la source est `clip.video.duration_s`, toujours renseignée par l'ingestion.)
- `editor_data` : en tête, après `owned_clip`,
  `if clip.files_expired_at is not None: raise HTTPException(410, "Clip expiré")` ; puis
  `plan = read_plan(clip)` ; `all_words = [] if v.source_expired_at else read_transcript(v.id)["words"]` ;
  `"duration": v.duration_s` ; `"assets": asset_names(clip)` ; `"source_available": source_available(clip)` ;
  supprimer `folder`.
- `video_source` :

```python
    @router.get("/videos/{video_id}/source")
    def video_source(video_id: int, request: Request, s: SessionDep) -> RedirectResponse:
        video = owned_video(request, s, video_id)
        if video.source_expired_at is not None:
            raise HTTPException(404, "Source expirée : retouche impossible")
        return signed_redirect(source_key(video_id), "vidéo source supprimée", content_type="video/mp4")
```

- `check` : `plan = read_plan(clip)` ; `source_duration=clip.video.duration_s or float("inf")` ;
  `assets=set(asset_names(clip))`.
- `upload` : dans le bloc `with tempfile…`, remplacer les trois lignes `folder = …` / `mkdir` / `write_bytes` par
  `blobstore.put_file(asset_key(clip.video_id, clip.id, safe), Path(tmp.name))`.
- `get_asset` : `return signed_redirect(asset_key(clip.video_id, clip.id, SAFE.sub("_", name)),
  "fichier importé introuvable")` (type `RedirectResponse`).
- `render_montage` : `if not source_available(clip): raise HTTPException(409, "vidéo source supprimée : rendu
  impossible")` ; `plan = read_plan(clip)`.

- [ ] **Étape 8 : supprimer les anciennes fonctions de `storage.py`**

`grep -rn "video_dir\|clip_dir\|assets_dir\|atomic_write_text" clipfactory tests` ne doit plus rien trouver hors de
`storage.py` et `tests/test_storage.py` (`settings.assets_dir`, le dossier des effets sonores, reste). Supprimer
`video_dir`, `clip_dir`, `assets_dir`, `atomic_write_text` de `storage.py` et leurs tests de `tests/test_storage.py`
(garder `test_atomic_path_leaves_nothing_on_error`, `atomic_path` sert à `detect.ensure_model`).

- [ ] **Étape 9 : lancer les tests**

`docker compose run --rm test pytest -q tests/api tests/test_storage.py` puis
`docker compose run --rm test pytest -q -m "not gpu"` (tout le Python). Attendu : tout passe.

- [ ] **Étape 10 : contrôle du relais Next.js (Review Focus 1)**

`docker compose restart api && curl -sI "http://127.0.0.1:3010/backend/landing/clips/$(docker compose exec -T db psql -U clip -tAc 'select id from clip order by id limit 1')/video"`
Attendu : `HTTP/1.1 307` et `location: http://localhost:9000/clipy-dev/…` (le relais `/backend` de Next.js transmet la
redirection sans la suivre). Si le clip n'est pas un clip de démonstration, la réponse est 404 : prendre un id de
`config/landing.yaml` (`demo_clips`). Avant la migration des données (tâche 8), le lien signé lui-même répond 404 —
seul le 307 compte ici. Si Next.js suit la redirection au lieu de la transmettre, s'arrêter et le signaler.

- [ ] **Étape 11 : commit**

```bash
git add clipfactory/api clipfactory/storage.py tests/api tests/test_storage.py
git commit -m "feat(api): fichiers servis par liens signés du stockage"
```

---

### Tâche 8 : migration de l'existant et règles du bucket R2

**Fichiers :**
- Créer : `clipfactory/storage_admin.py`, `tests/test_storage_admin.py`
- Modifier : `clipfactory/cli.py`, `tests/test_cli.py`

**Interfaces :**
- Consomme : `blobstore`, modèles (tâche 3).
- Produit : `storage_admin.migrate(s, data_dir, *, dry_run=False, with_debug=False) -> MigrationReport` ;
  `MigrationReport(copied: int, skipped: int, converted: int, missing: list[str])` ; `MIGRATED` (motif des fichiers
  copiés) ; commandes `clip storage migrate [--dry-run] [--with-debug]`, `clip storage cors`,
  `clip storage lifecycle [--days 120]`.

- [ ] **Étape 1 : tests (ils échouent)** — `tests/test_storage_admin.py` :

```python
from clipfactory.db.models import Clip, Moment, Render, Template, Video
from clipfactory.storage_admin import migrate


def seed(session, profile, data_dir):
    v = Video(profile_id=profile.id, sha256="abc", state="done")
    session.add(v)
    session.flush()
    m = Moment(video_id=v.id, start_s=0, end_s=5, score=8, hook="h", reason="", title_idea="t", flags=[],
               selected=True, prompt_version="v")
    c = Clip(video_id=v.id, moment=m, start_s=0, end_s=5, state="to_review")
    session.add(c)
    session.flush()
    vd = data_dir / "videos" / str(v.id)
    cd = vd / "clips" / str(c.id)
    files = {vd / "source.mp4": b"src", vd / "transcript.json": b"{}", vd / "speakers.npy": b"npy",
             cd / "plan.json": b"{}", cd / "renders" / "classic.mp4": b"mp4", cd / "subs-classic.ass": b"ass",
             cd / "qa.png": b"png", cd / "thumb.jpg": b"jpg", cd / "assets" / "a.png": b"a",
             cd / "debug-classic.mp4": b"dbg", cd / "sfx-classic.wav": b"wav", cd / ".x.tmp.mp4": b"tmp",
             vd / "tmpabc" / "dl.mp4": b"partiel"}
    for path, data in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    c.plan_path = str(cd / "plan.json")
    tpl = session.query(Template).filter_by(name="classic").one()
    session.add(Render(clip_id=c.id, template_id=tpl.id, path=str(cd / "renders" / "classic.mp4"), duration_s=5,
                       size_bytes=3))
    session.commit()
    return v, c


def test_migrate_copies_converts_and_checks(session, profile, data_dir, store):
    v, c = seed(session, profile, data_dir)
    report = migrate(session, data_dir)
    prefix = f"videos/{v.id}/"
    assert sorted(store.list_keys(prefix)) == sorted(prefix + k for k in (
        "source.mp4", "transcript.json", "speakers.npy", f"clips/{c.id}/plan.json",
        f"clips/{c.id}/renders/classic.mp4", f"clips/{c.id}/subs-classic.ass", f"clips/{c.id}/qa.png",
        f"clips/{c.id}/thumb.jpg", f"clips/{c.id}/assets/a.png"))           # ni debug, ni sfx, ni temporaires
    session.expire_all()
    assert session.get(Clip, c.id).plan_path == f"{prefix}clips/{c.id}/plan.json"
    assert session.query(Render).one().path == f"{prefix}clips/{c.id}/renders/classic.mp4"
    assert (report.copied, report.converted, report.missing) == (9, 2, [])
    assert (data_dir / "videos" / str(v.id) / "source.mp4").exists()          # data/ n'est pas modifié


def test_migrate_is_resumable_and_lists_missing(session, profile, data_dir, store):
    v, c = seed(session, profile, data_dir)
    migrate(session, data_dir)
    again = migrate(session, data_dir)
    assert (again.copied, again.skipped) == (0, 9)
    store.delete(f"videos/{v.id}/clips/{c.id}/renders/classic.mp4")
    (data_dir / "videos" / str(v.id) / "clips" / str(c.id) / "renders" / "classic.mp4").unlink()
    assert migrate(session, data_dir).missing == [f"videos/{v.id}/clips/{c.id}/renders/classic.mp4"]


def test_dry_run_changes_nothing(session, profile, data_dir, store):
    v, c = seed(session, profile, data_dir)
    report = migrate(session, data_dir, dry_run=True)
    assert report.copied == 9 and list(store.list_keys("videos/")) == []
    session.expire_all()
    assert session.get(Clip, c.id).plan_path.startswith("/")


def test_with_debug_copies_debug_videos(session, profile, data_dir, store):
    v, c = seed(session, profile, data_dir)
    migrate(session, data_dir, with_debug=True)
    assert store.exists(f"videos/{v.id}/clips/{c.id}/debug-classic.mp4")
```

Dans `tests/test_cli.py`, ajouter un test : `clip storage cors` affiche le JSON de `CORS_RULES` et un message
d'instructions quand `blobstore.set_cors` lève `ClientError` (simuler avec `monkeypatch` ; utiliser le `CliRunner`
déjà employé dans ce fichier).

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_storage_admin.py tests/test_cli.py` — attendu : `ImportError`.

- [ ] **Étape 3 : `clipfactory/storage_admin.py`**

```python
"""Administration du stockage : migration de data/videos vers le stockage objet (relançable, data/ intact)."""
import re
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory import blobstore
from clipfactory.db.models import Clip, Render, Video, VideoState
from clipfactory.storage import source_key

# fichiers copiés (clé = chemin relatif à data/) ; debug-*.mp4 seulement avec --with-debug
MIGRATED = re.compile(r"^videos/\d+/(source\.mp4|transcript\.json|speakers\.npy|clips/\d+/(plan\.json|"
                      r"renders/[^/]+\.mp4|subs-[^/]+\.ass|qa\.png|thumb\.jpg|assets/[^/]+))$")
DEBUG = re.compile(r"^videos/\d+/clips/\d+/debug-[^/]+\.mp4$")
KEY = re.compile(r"(videos/\d+/.*)$")


@dataclass
class MigrationReport:
    copied: int = 0
    skipped: int = 0
    converted: int = 0
    missing: list[str] = field(default_factory=list)


def to_key(path: str) -> str:
    """Chemin absolu …/videos/<n>/… → clé videos/<n>/… ; une clé reste inchangée."""
    found = KEY.search(path)
    return found.group(1) if path.startswith("/") and found else path


def migrate(s: Session, data_dir: Path, *, dry_run: bool = False, with_debug: bool = False) -> MigrationReport:
    report = MigrationReport()
    root = data_dir / "videos"
    for path in sorted(p for p in root.rglob("*") if p.is_file()) if root.exists() else []:
        key = path.relative_to(data_dir).as_posix()
        if not (MIGRATED.match(key) or (with_debug and DEBUG.match(key))):
            continue
        info = blobstore.stat(key)
        if info is not None and info.size == path.stat().st_size:
            report.skipped += 1
            continue
        if not dry_run:
            blobstore.put_file(key, path)
        report.copied += 1
    for row in s.scalars(select(Render).where(Render.path.like("/%"))):
        row.path = to_key(row.path)
        report.converted += 1
    for clip in s.scalars(select(Clip).where(Clip.plan_path.like("/%"))):
        clip.plan_path = to_key(clip.plan_path)
        report.converted += 1
    if dry_run:
        s.rollback()
        return report
    s.commit()
    referenced = [r.path for r in s.scalars(select(Render).join(Clip).where(Clip.files_expired_at.is_(None)))]
    referenced += [c.plan_path for c in s.scalars(select(Clip).where(Clip.plan_path.is_not(None),
                                                                     Clip.files_expired_at.is_(None)))]
    referenced += [source_key(v.id) for v in s.scalars(select(Video).where(
        Video.source_expired_at.is_(None), Video.sha256.is_not(None),
        Video.state.not_in([VideoState.FAILED, VideoState.DUPLICATE])))]
    report.missing = sorted(k for k in set(referenced) if not blobstore.exists(k))
    return report
```

Si `Render.path` de la jointure `select(Render).join(Clip)` est ambiguë, écrire
`.join(Clip, Render.clip_id == Clip.id)`.

- [ ] **Étape 4 : commandes** — dans `clipfactory/cli.py`, après `storage_init` :

```python
@storage_app.command("migrate")
def storage_migrate(dry_run: bool = typer.Option(False, "--dry-run", help="affiche sans rien copier ni modifier"),
                    with_debug: bool = typer.Option(False, "--with-debug", help="copie aussi les vidéos de debug")) -> None:
    """Copie data/videos dans le stockage et convertit les chemins de la base en clés (relançable, data/ intact)."""
    from clipfactory.db.session import session_factory
    from clipfactory.storage_admin import migrate
    with session_factory()() as s:
        r = migrate(s, get_settings().data_dir, dry_run=dry_run, with_debug=with_debug)
    typer.echo(f"{'à copier' if dry_run else 'copiés'} : {r.copied} — déjà présents : {r.skipped} — "
               f"chemins convertis : {r.converted}")
    for key in r.missing:
        typer.echo(f"manquant dans le stockage : {key}", err=True)
    if r.missing:
        raise typer.Exit(1)


@storage_app.command("cors")
def storage_cors() -> None:
    """Applique la règle CORS du bucket (R2) ; sans le droit, affiche le JSON à coller dans Cloudflare."""
    import json

    from botocore.exceptions import ClientError

    from clipfactory import blobstore
    try:
        blobstore.set_cors()
        typer.echo(f"règle CORS appliquée au bucket {get_settings().s3_bucket}")
    except ClientError:
        typer.echo("la clé n'a pas le droit de modifier le bucket : coller cette règle dans Cloudflare "
                   "(R2 > bucket > Settings > CORS policy) :")
        typer.echo(json.dumps(blobstore.CORS_RULES["CORSRules"], indent=2))


@storage_app.command("lifecycle")
def storage_lifecycle(days: int = typer.Option(120, help="âge maximal d'un objet, en jours")) -> None:
    """Filet de sécurité (R2) : le stockage supprime tout objet plus vieux que DAYS jours."""
    from botocore.exceptions import ClientError

    from clipfactory import blobstore
    try:
        blobstore.set_expiration(days)
        typer.echo(f"expiration à {days} jours appliquée au bucket {get_settings().s3_bucket}")
    except ClientError:
        typer.echo(f"la clé n'a pas le droit de modifier le bucket : dans Cloudflare (R2 > bucket > Settings > "
                   f"Object lifecycle rules), ajouter une règle « supprimer les objets après {days} jours »")
```

- [ ] **Étape 5 : lancer les tests**

`docker compose run --rm test pytest -q tests/test_storage_admin.py tests/test_cli.py` — attendu : tout passe.

- [ ] **Étape 6 : commit**

```bash
git add clipfactory/storage_admin.py clipfactory/cli.py tests/test_storage_admin.py tests/test_cli.py
git commit -m "feat(stockage): migration de data/ et règles du bucket R2"
```

- [ ] **Étape 7 : migrer la pile de développement (données réelles)**

1. Sauvegarde de la base :
   `docker compose exec -T db pg_dump -U clip clip > /tmp/claude-1000/-home-elies-projets-clipping/ce25d9db-b26b-48d5-b5f3-fca44b07dca2/scratchpad/clip-avant-d1.sql`
   (vérifier que le fichier n'est pas vide).
2. `docker compose up -d --build api worker-io worker-gpu` (minio et minio-init démarrent avec ; l'API applique la
   migration Alembic au démarrage). `docker compose logs api | grep -i alembic` : la révision `b8e4d2f6a9c1` est
   appliquée.
3. `docker compose exec api clip storage migrate --dry-run`, puis `docker compose exec api clip storage migrate`.
   Attendu : aucun « manquant » (s'il y en a, les lister dans le rapport de tâche : fichier absent de `data/` aussi).
4. Contrôle : `curl -sL -o /dev/null -w "%{http_code} %{content_type}\n" "http://127.0.0.1:3010/backend/landing/clips/<id de démo>/video"`
   → `200 video/mp4` (le navigateur de l'hôte suit le 307 vers `localhost:9000`).
5. Ne rien supprimer dans `data/` (sauvegarde).

---

### Tâche 9 : site — liens signés, éditeur en CORS, clips expirés ; e2e

**Fichiers :**
- Modifier : `web/src/components/editor/Preview.tsx`, `web/src/app/[locale]/app/clips/[id]/page.tsx`,
  `web/src/components/editor/RenderBar.tsx`, `web/src/lib/backoffice.ts`, `web/messages/fr.json`,
  `web/messages/en.json`, `web/e2e/lighthouse/run.mjs`
- Créer : `web/e2e/conftest.py`, `web/e2e/test_storage.py`
- Tests unitaires concernés : ceux de `RenderBar` et de la page clip s'ils existent (`*.test.tsx` voisins)

**Interfaces :**
- Consomme : `/clips/{id}/render?…&download=1`, `MeClip.expired` (tâche 7).

- [ ] **Étape 1 : éditeur — fichiers importés en CORS**

Dans `web/src/components/editor/Preview.tsx`, dans la boucle qui crée les éléments (`for (const [key, asset] of
wanted)`), juste avant `el.src = url;` :

```tsx
      // fichier servi par le stockage (autre origine, après redirection) : la page est isolée (COEP) et l'aperçu
      // dessine l'élément dans un canvas, il doit donc être chargé en CORS
      el.crossOrigin = "anonymous";
```

(la vidéo source a déjà `crossOrigin="anonymous"`.)

- [ ] **Étape 2 : boutons « Télécharger »**

- Page clip : `href={src}` du bouton de téléchargement devient `href={`${src}&download=1`}` (le lecteur garde `src`).
- `RenderBar.tsx` : le lien de téléchargement devient `href={`${BACKEND}${status.render_url}&download=1`}`.

(`render_url` contient toujours `?template=…`, d'où `&`.) Mettre à jour les tests unitaires qui vérifient ces `href`.

- [ ] **Étape 3 : clip expiré, source expirée**

- `web/src/lib/backoffice.ts` : ajouter `expired: boolean;` au type `MeClip` (et aux données de test qui construisent
  un `MeClip`, à `false`).
- Page clip : si `clip.expired`, le cadre vide affiche `t("expired")` au lieu de `t("noRender")`, et le bouton
  « Modifier » n'est pas rendu.
- Messages — `fr.json` : `clip.expired` = `"Clip expiré"` ; `editor.readOnly` = `"Source expirée : retouche
  impossible"` ; `editor.render.blocked.readOnly` (clé existante, chemin exact à vérifier dans le fichier) =
  `"Source expirée : retouche impossible"`. `en.json` : `clip.expired` = `"Clip expired"` ; les deux `readOnly` =
  `"Source expired: editing unavailable"`.

- [ ] **Étape 4 : tests unitaires et types**

`docker compose run --rm web npm test && docker compose run --rm web npx tsc --noEmit` — attendu : tout passe.

- [ ] **Étape 5 : relais du stockage dans les conteneurs e2e et Lighthouse**

`web/e2e/conftest.py` :

```python
"""Les liens signés du stockage visent http://localhost:9000 (adresse vue par le navigateur de l'hôte) : dans ce
conteneur, un relais TCP les renvoie vers le service minio (même en-tête Host : la signature reste valide)."""
import os
import socket
import threading

import pytest


def _pipe(src: socket.socket, dst: socket.socket) -> None:
    try:
        while data := src.recv(65536):
            dst.sendall(data)
    except OSError:
        pass
    finally:
        for sock in (src, dst):
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        src.close()


def _serve(listener: socket.socket, target: tuple[str, int]) -> None:
    while True:
        try:
            client, _ = listener.accept()
        except OSError:
            return
        try:
            upstream = socket.create_connection(target)
        except OSError:
            client.close()
            continue
        threading.Thread(target=_pipe, args=(client, upstream), daemon=True).start()
        threading.Thread(target=_pipe, args=(upstream, client), daemon=True).start()


@pytest.fixture(scope="session", autouse=True)
def storage_relay():
    host, _, port = os.environ.get("E2E_S3_RELAY", "minio:9000").partition(":")
    listener = socket.create_server(("127.0.0.1", 9000))
    threading.Thread(target=_serve, args=(listener, (host, int(port))), daemon=True).start()
    yield
    listener.close()
```

`web/e2e/lighthouse/run.mjs` : en tête (après les imports existants), ajouter

```js
import net from "node:net";

// liens signés du stockage (http://localhost:9000, adresse vue par le navigateur de l'hôte) : relais vers minio
net.createServer((client) => {
  const upstream = net.connect(9000, "minio");
  client.pipe(upstream).pipe(client);
  client.on("error", () => upstream.destroy());
  upstream.on("error", () => client.destroy());
}).listen(9000, "127.0.0.1").unref();
```

(si `run.mjs` utilise `require`, écrire l'équivalent `const net = require("node:net")`.)

- [ ] **Étape 6 : test e2e** — `web/e2e/test_storage.py` :

```python
"""Fichiers servis par liens signés du stockage objet : lecture et téléchargement d'un clip depuis le navigateur."""
import urllib.request

from playwright.sync_api import expect, sync_playwright

from helpers import BASE, CLIP, account_owning_clip, log_in


def test_clip_plays_and_downloads_from_storage():
    with account_owning_clip() as email, sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        log_in(page, email, f"/fr/app/clips/{CLIP}")
        video = page.locator("main video")
        expect(video).to_be_visible()
        page.wait_for_function("v => v.readyState >= 1", arg=video.element_handle(), timeout=20000)
        assert video.evaluate("v => v.currentSrc").startswith(f"{BASE}/backend/clips/{CLIP}/render")
        # la ressource réellement lue vient du stockage (redirection suivie)
        with page.expect_response(lambda r: r.url.startswith("http://localhost:9000/")) as resp:
            video.evaluate("v => { v.currentTime = 1; }")
        assert resp.value.status in (200, 206)
        link = page.get_by_role("link", name="Télécharger")
        assert link.get_attribute("href").endswith("&download=1")
        with page.expect_download() as dl:
            link.click()
        assert dl.value.suggested_filename == f"clipy-clip-{CLIP}.mp4"
        browser.close()
```

Si la page ne lance pas de requête vers le stockage au déplacement (tout déjà en mémoire), remplacer l'attente de
réponse par `page.reload()` encadré de `page.expect_response(...)`. L'e2e de l'éditeur existant (`test_editor.py`)
vérifie l'aperçu (canvas) : il doit passer sans changement, la source venant désormais de MinIO.

- [ ] **Étape 7 : lancer l'e2e et Lighthouse**

`docker compose restart api worker-io worker-gpu web` puis `docker compose --profile tools run --rm e2e`, **puis
seulement après** `docker compose --profile tools run --rm lighthouse` (jamais en parallèle : ils partagent le clip
`E2E_CLIP_ID`). Attendu : tout passe, scores Lighthouse inchangés.

- [ ] **Étape 8 : commit**

```bash
git add web/src web/messages web/e2e
git commit -m "feat(site): lecture des clips par liens signés et clips expirés"
```

---

### Tâche 10 : documentation et vérification complète

**Fichiers :**
- Modifier : `README.md`, `.env.example`, `docs/superpowers/specs/2026-10-03-stockage-objet-design.md` (seulement
  si l'implémentation a dû s'en écarter)
- Créer : `.env.staging.example`

- [ ] **Étape 1 : `.env.example`**

Remplacer `CF_RETENTION_DAYS=30` par :

```bash
# Conservation : source et transcription (jours après l'ajout), fichiers d'un clip (jours après son dernier rendu)
CF_SOURCE_RETENTION_DAYS=30
CF_CLIP_RETENTION_DAYS=90
# Vidéos de debug (cadrage annoté) envoyées dans le stockage avec chaque rendu
CF_DEBUG_VIDEOS=false
# Stockage : rien à mettre ici en local (MinIO de Compose). R2 staging : voir .env.staging.example — jamais dans .env.
```

- [ ] **Étape 2 : `.env.staging.example`**

```bash
# Stockage Cloudflare R2 (staging). Copier en .env.staging (ignoré par git) et remplir avec un jeton R2
# « Object Read & Write » limité au bucket clipy-staging. Lancement :
#   CF_EXTRA_ENV_FILE=.env.staging docker compose up -d api worker-io worker-gpu
# Retour au MinIO local : docker compose up -d api worker-io worker-gpu (sans la variable).
CF_S3_ENDPOINT=https://<id-du-compte>.r2.cloudflarestorage.com
CF_S3_PUBLIC_ENDPOINT=https://<id-du-compte>.r2.cloudflarestorage.com
CF_S3_BUCKET=clipy-staging
CF_S3_REGION=auto
CF_S3_ACCESS_KEY_ID=
CF_S3_SECRET_ACCESS_KEY=
```

- [ ] **Étape 3 : README**

Ajouter une section « Stockage » (après la section qui décrit les services) :
- MinIO tourne dans Compose (console : http://localhost:9001, identifiants de dev `clipy` / `clipy-dev-secret`) ; les
  fichiers ne sont plus dans `data/videos` (gardé en sauvegarde) ; `data/inbox` sert toujours aux fichiers locaux.
- Liens signés valables 4 h ; le navigateur doit joindre `CF_S3_PUBLIC_ENDPOINT` (`http://localhost:9000` en local).
- Conservation 30 j / 90 j, tâche de nettoyage quotidienne ; « Clip expiré » / « Source expirée ».
- Migration : `docker compose exec api clip storage migrate [--dry-run] [--with-debug]`.
- R2 staging : `.env.staging` (modèle `.env.staging.example`), `CF_EXTRA_ENV_FILE=.env.staging docker compose up -d
  api worker-io worker-gpu`, puis `clip storage cors` et `clip storage lifecycle` (une fois).
- Tests : bucket `clipy-test` (`clipy-test-gpu` pour le GPU), vidé à chaque test ; jamais R2.
Remplacer toute mention de `CF_RETENTION_DAYS` et des fichiers sous `data/videos` dans le README.

- [ ] **Étape 4 : vérification complète**

`./scripts/test.sh --tout` (Python complet, site, e2e, puis Lighthouse). Attendu : « Tout est passé. »
Lancer aussi `docker compose --profile tools run --rm test-gpu pytest -q -m gpu` (GPU, long).

- [ ] **Étape 5 : contrôle manuel sur la pile de dev**

Dans le navigateur de l'hôte (http://127.0.0.1:3010, compte de test e2e ou compte jetable — pas le compte réel) :
liste des clips avec miniatures, page d'un clip (lecture, téléchargement `clipy-clip-<id>.mp4`), éditeur (aperçu
visible, rendu d'un montage). Ajouter une courte vidéo par `docker compose exec api clip add <fichier>` et vérifier
qu'elle traverse le pipeline jusqu'au contrôle qualité, sans rien créer sous `data/videos`.

- [ ] **Étape 6 : commit**

```bash
git add README.md .env.example .env.staging.example docs/superpowers/specs/2026-10-03-stockage-objet-design.md
git commit -m "docs(stockage): MinIO, R2 staging, conservation et migration"
```

- [ ] **Étape 7 : vérification R2 staging (manuelle, avec l'utilisateur)**

Seulement quand l'utilisateur a créé `.env.staging` (ne jamais le lire) :
`CF_EXTRA_ENV_FILE=.env.staging docker compose up -d api worker-io worker-gpu`, puis
`docker compose exec api clip storage cors` et `… clip storage lifecycle`, ajout d'une courte vidéo, lecture et
téléchargement d'un clip depuis R2, éditeur (aperçu). Revenir ensuite au MinIO local
(`docker compose up -d api worker-io worker-gpu`).
