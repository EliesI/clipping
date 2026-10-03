"""Rapports de violation de la Content-Security-Policy (en-tête Report-Only du site, voir docs/deploiement.md) :
public, corps limité, limite de débit par IP ; journalise la directive, l'adresse bloquée et la page au niveau
WARNING et répond toujours 204, sans jamais lever d'erreur."""
import json
import logging

from fastapi import APIRouter, Request, Response

from clipfactory import ratelimit
from clipfactory.api.deps import SessionDep

log = logging.getLogger("clipfactory.csp")
router = APIRouter()
MAX_BODY = 16 * 1024


def _clean(value: object) -> str:
    """Valeur venue du navigateur, donc non fiable : une ligne, 200 caractères au plus."""
    return " ".join(str(value if value is not None else "").split())[:200]


def _violations(payload: object) -> list[dict]:
    """Format `application/csp-report` (un objet « csp-report ») ou `application/reports+json` (liste de rapports)."""
    items = payload if isinstance(payload, list) else [payload]
    out = []
    for item in items[:10]:
        if not isinstance(item, dict):
            continue
        body = item.get("csp-report") if "csp-report" in item else item.get("body")
        if not isinstance(body, dict):
            continue
        out.append({
            "directive": body.get("effective-directive") or body.get("effectiveDirective")
                         or body.get("violated-directive") or body.get("violatedDirective"),
            "blocked": body.get("blocked-uri") if "blocked-uri" in body else body.get("blockedURL"),
            "page": body.get("document-uri") or body.get("documentURL"),
        })
    return out


@router.post("/csp-report", status_code=204)
async def csp_report(request: Request, s: SessionDep) -> Response:
    try:
        if int(request.headers.get("content-length") or 0) > MAX_BODY:
            return Response(status_code=204)
        raw = b""
        async for chunk in request.stream():
            raw += chunk
            if len(raw) > MAX_BODY:
                return Response(status_code=204)
        if ratelimit.over(s, "csp_ip", ratelimit.client_ip(request)):
            return Response(status_code=204)
        ratelimit.record(s, "csp_ip", ratelimit.client_ip(request))
        s.commit()
        for v in _violations(json.loads(raw or b"null")):
            log.warning("csp violation : directive=%s bloqué=%s page=%s",
                        _clean(v["directive"]), _clean(v["blocked"]), _clean(v["page"]))
    except Exception:   # noqa: BLE001 — un rapport illisible ne doit jamais produire d'erreur
        pass
    return Response(status_code=204)
