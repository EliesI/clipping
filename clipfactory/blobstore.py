"""Stockage objet compatible S3 (RustFS en local, Cloudflare R2 en ligne) : seul module qui lui parle.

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
        if code in ("404", "NoSuchKey", "NotFound", "NoSuchUpload") or status == 404:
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
            done = _s3().delete_objects(Bucket=_bucket(), Delete={"Objects": [{"Key": k} for k in keys[i:i + 1000]],
                                                                  "Quiet": True})
        if done.get("Errors"):
            raise StorageUnavailable(f"{len(done['Errors'])} suppressions refusées sous {prefix} : "
                                     f"{done['Errors'][0].get('Code')}")
    return len(keys)


def list_objects(prefix: str) -> Iterator[tuple[str, ObjectInfo]]:
    with _errors(prefix):
        for page in _s3().get_paginator("list_objects_v2").paginate(Bucket=_bucket(), Prefix=prefix):
            for obj in page.get("Contents", []):
                yield obj["Key"], ObjectInfo(size=obj["Size"], etag=obj["ETag"].strip('"'),
                                             last_modified=obj["LastModified"])


# Envoi en plusieurs parties (fichiers envoyés depuis le site) : visible seulement après multipart_complete.
def multipart_start(key: str, content_type: str | None = None) -> str:
    with _errors(key):
        return _s3().create_multipart_upload(Bucket=_bucket(), Key=key,
                                             ContentType=_type(key, content_type))["UploadId"]


def multipart_put(key: str, upload_id: str, number: int, data: bytes) -> None:
    with _errors(key):
        _s3().upload_part(Bucket=_bucket(), Key=key, UploadId=upload_id, PartNumber=number, Body=data)


def multipart_parts(key: str, upload_id: str) -> list[dict]:
    parts = []
    with _errors(key):
        for page in _s3().get_paginator("list_parts").paginate(Bucket=_bucket(), Key=key, UploadId=upload_id):
            parts += [{"PartNumber": p["PartNumber"], "ETag": p["ETag"]} for p in page.get("Parts", [])]
    return sorted(parts, key=lambda p: p["PartNumber"])


def multipart_complete(key: str, upload_id: str) -> None:
    parts = multipart_parts(key, upload_id)
    with _errors(key):
        _s3().complete_multipart_upload(Bucket=_bucket(), Key=key, UploadId=upload_id,
                                        MultipartUpload={"Parts": parts})


def multipart_abort(key: str, upload_id: str) -> None:
    try:
        with _errors(key):
            _s3().abort_multipart_upload(Bucket=_bucket(), Key=key, UploadId=upload_id)
    except StorageNotFound:
        pass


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
    """Crée le bucket s'il manque (serveur local) ; sur R2 il existe déjà et la clé n'a pas le droit d'en créer."""
    try:
        with _errors(_bucket()):
            _s3().head_bucket(Bucket=_bucket())
    except StorageNotFound:
        with _errors(_bucket()):
            _s3().create_bucket(Bucket=_bucket())


def ping() -> bool:
    """Le bucket répond (surveillance, /health) ; ne lève jamais."""
    try:
        _s3().head_bucket(Bucket=_bucket())
        return True
    except Exception:
        return False


def set_cors() -> None:
    with _errors(_bucket()):
        _s3().put_bucket_cors(Bucket=_bucket(), CORSConfiguration=CORS_RULES)


def set_expiration(days: int) -> None:
    """Filet de sécurité : le stockage supprime les objets de `uploads/` plus vieux que `days` jours. Pas `videos/` :
    seule la tâche de nettoyage y touche (les clips de démo de la page d'accueil en sont exclus)."""
    with _errors(_bucket()):
        _s3().put_bucket_lifecycle_configuration(Bucket=_bucket(), LifecycleConfiguration={"Rules": [{
            "ID": f"expiration-{days}j", "Status": "Enabled", "Filter": {"Prefix": "uploads/"},
            "Expiration": {"Days": days}},
            {"ID": "envois-abandonnes", "Status": "Enabled", "Filter": {"Prefix": "uploads/"},
             "AbortIncompleteMultipartUpload": {"DaysAfterInitiation": 1}}]})
