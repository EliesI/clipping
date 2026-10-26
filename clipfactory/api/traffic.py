"""Mesure d'audience : pages ouvertes (appelé par le proxy du site) et bilan de la ligne de commande
(`clip trafic`)."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from clipfactory import ratelimit, traffic
from clipfactory.api.deps import SessionDep, require_admin
from clipfactory.landing import load_landing
from clipfactory.settings import get_settings

router = APIRouter()
admin = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])


class VisitIn(BaseModel):
    path: str = Field(min_length=1, max_length=500)
    ip: str = Field(default="", max_length=64)
    user_agent: str = Field(default="", max_length=500)
    source: str | None = Field(default=None, max_length=200)      # valeur du cookie clipy_src
    country: str | None = Field(default=None, max_length=8)


@router.post("/visit", status_code=204)
def visit(body: VisitIn, request: Request, s: SessionDep) -> Response:
    """Page ouverte par un visiteur non connecté ; au-delà de 600 par heure et par adresse : ignorée."""
    ip = body.ip or ratelimit.client_ip(request)
    if not ratelimit.over(s, "visit_ip", ip):
        ratelimit.record(s, "visit_ip", ip)
        traffic.record_visit(s, ip=ip, user_agent=body.user_agent, path=body.path, cookie=body.source,
                             country=body.country)
        s.commit()
    return Response(status_code=204)


@admin.get("/traffic")
def report(s: SessionDep, since: str | None = None, by: str = "source") -> dict:
    if by not in ("source", "campagne", "jour"):
        raise HTTPException(422, {"code": "bad_by"})
    try:
        start = date.fromisoformat(since) if since else date.today() - timedelta(days=13)
    except ValueError:
        raise HTTPException(422, {"code": "bad_date"}) from None
    prices = {p.key: float(p.price_eur) for p in load_landing(get_settings().config_dir).plans}
    return {"since": start.isoformat(), "by": by, "rows": traffic.report(s, start, by, prices)}
