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
