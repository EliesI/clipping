"""Mesure d'audience interne : visiteurs par jour (sans cookie ni adresse IP gardée : empreinte du jour, salée) et
source de chaque inscription (cookie `clipy_src` posé par le proxy du site : `?utm_source=` ou site d'origine).
Bilan jour par jour, par source ou par campagne : visiteurs → inscrits → 1re vidéo → abonnés (`clip trafic`)."""
import hashlib
import logging
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from urllib.parse import unquote, urlparse

from sqlalchemy import create_engine, delete, func, literal, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from clipfactory.db.models import AppUser, Subscription, Video, Visit
from clipfactory.settings import get_settings

log = logging.getLogger(__name__)
COOKIE = "clipy_src"
RETENTION = timedelta(days=395)          # 13 mois
DIRECT = "direct"
PAYING = ("active", "past_due")
_SLUG = re.compile(r"[^a-z0-9._-]+")
# sites d'origine connus : nom court (le reste : domaine sans www.)
_HOSTS = {"google": "google", "bing": "bing", "duckduckgo": "duckduckgo", "tiktok": "tiktok", "instagram": "instagram",
          "facebook": "facebook", "fb": "facebook", "youtube": "youtube", "youtu": "youtube", "t": "x", "twitter": "x",
          "x": "x", "reddit": "reddit", "linkedin": "linkedin", "discord": "discord", "twitch": "twitch",
          "snapchat": "snapchat", "pinterest": "pinterest", "whatsapp": "whatsapp", "telegram": "telegram"}
_RETURNS = ("checkout.stripe.com", "billing.stripe.com", "accounts.google.com")   # retours de paiement ou de connexion


def _slug(value: str, size: int) -> str:
    return _SLUG.sub("-", unquote(value).strip().lower()).strip("-")[:size]


def host_source(referrer: str | None) -> str | None:
    """Site d'origine d'une visite (None : aucun, ou le site lui-même)."""
    host = (urlparse(referrer).hostname or "") if referrer else ""
    host = host.removeprefix("www.").removeprefix("m.")
    if not host or host.endswith("clipy.fr") or host in ("localhost", "127.0.0.1") or host in _RETURNS:
        return None
    for part in host.split(".")[:-1][::-1][:2]:
        if part in _HOSTS:
            return _HOSTS[part]
    return _slug(host, 60) or None


def parse_cookie(value: str | None) -> tuple[str, str | None]:
    """`source|campagne` (posé par le proxy du site) → (source, campagne) ; sans cookie : direct."""
    if not value:
        return DIRECT, None
    raw, _, campaign = value.partition("|")
    if raw.startswith("@"):               # site d'origine brut
        return host_source("https://" + raw[1:]) or DIRECT, None
    return _slug(raw, 60) or DIRECT, _slug(campaign, 80) or None


def visitor_id(day: date, ip: str, user_agent: str) -> str:
    """Empreinte du visiteur pour un jour : impossible à relier d'un jour à l'autre ni à une adresse."""
    salt = get_settings().token_key or "clipy"
    return hashlib.sha256(f"{salt}|{day.isoformat()}|{ip}|{user_agent}".encode()).hexdigest()[:32]


def record_visit(s: Session, *, ip: str, user_agent: str, path: str, cookie: str | None, country: str | None,
                 now: datetime | None = None) -> None:
    """Page ouverte : 1re du jour → ligne (source, campagne, page d'arrivée, pays) ; suivantes → pages + 1."""
    day = (now or datetime.now(timezone.utc)).date()
    source, campaign = parse_cookie(cookie)
    landing = re.sub(r"^/(fr|en)(?=/|$)", "", path.split("?")[0])[:200] or "/"
    s.execute(insert(Visit).values(day=day, visitor=visitor_id(day, ip, user_agent), source=source, campaign=campaign,
                                   landing=landing, country=(country or "")[:2].upper() or None, pages=1)
              .on_conflict_do_update(index_elements=["day", "visitor"], set_={"pages": Visit.pages + 1}))


def attach_source(user: AppUser, cookie: str | None) -> None:
    """Inscription : source et campagne du cookie `clipy_src` (direct sans cookie)."""
    user.signup_source, user.signup_campaign = parse_cookie(cookie)


def purge(s: Session, older_than: timedelta = RETENTION) -> int:
    cutoff = (datetime.now(timezone.utc) - older_than).date()
    purge_umami(older_than)
    return s.execute(delete(Visit).where(Visit.day < cutoff)).rowcount or 0


# Umami (base « umami » du même serveur, en prod) ne supprime rien de lui-même : même durée que les visites
_UMAMI_PURGE = ("delete from event_data where created_at < :cutoff",
                "delete from session_data where created_at < :cutoff",
                "delete from revenue where created_at < :cutoff",
                "delete from website_event where created_at < :cutoff",
                "delete from session s where created_at < :cutoff"
                " and not exists (select 1 from website_event e where e.session_id = s.session_id)"
                " and not exists (select 1 from session_data d where d.session_id = s.session_id)"
                " and not exists (select 1 from revenue r where r.session_id = s.session_id)")


def purge_umami(older_than: timedelta = RETENTION) -> None:
    if get_settings().env != "prod":
        return
    url = make_url(get_settings().database_url).set(database="umami")
    engine = create_engine(url)
    try:
        with engine.begin() as c:
            for sql in _UMAMI_PURGE:
                c.execute(text(sql), {"cutoff": datetime.now(timezone.utc) - older_than})
    except Exception as e:      # statistiques seulement : la maintenance continue
        log.warning("purge d'Umami impossible : %s", e)
    finally:
        engine.dispose()


def report(s: Session, since: date, by: str = "source", prices: dict[str, float] | None = None) -> list[dict]:
    """Par jour et par source (ou campagne, ou tout confondu : `by="jour"`) : visiteurs, pages, inscrits, comptes
    ayant ajouté une vidéo, abonnés en cours et revenu mensuel de ces abonnés (cohorte du jour d'inscription).
    Les comptes écartés des indicateurs (tests) ne sont pas comptés."""
    prices = prices or {}
    key_visit = {"source": Visit.source, "campagne": func.coalesce(Visit.campaign, "-")}.get(by)
    rows: dict[tuple[str, str], dict] = defaultdict(lambda: {"visitors": 0, "pages": 0, "signups": 0, "active": 0,
                                                              "paying": 0, "mrr_eur": 0.0})
    key = (key_visit if key_visit is not None else literal("")).label("key")
    q = select(Visit.day, key, func.count(), func.sum(Visit.pages)).where(Visit.day >= since).group_by(Visit.day, key)
    for day, group, visitors, pages in s.execute(q):
        r = rows[(day.isoformat(), group)]
        r["visitors"], r["pages"] = int(visitors), int(pages or 0)
    has_video = select(Video.id).where(Video.owner_id == AppUser.id).exists()
    users = s.execute(select(AppUser.created_at, AppUser.signup_source, AppUser.signup_campaign, has_video,
                             Subscription.plan, Subscription.status)
                      .outerjoin(Subscription, Subscription.user_id == AppUser.id)
                      .where(AppUser.created_at >= datetime.combine(since, datetime.min.time(), timezone.utc),
                             AppUser.exclude_from_stats.is_(False)))
    for created, source, campaign, video, plan, status in users:
        group = {"source": source or "inconnue", "campagne": campaign or "-"}.get(by, "")   # inconnue : avant le suivi
        r = rows[(created.astimezone(timezone.utc).date().isoformat(), group)]
        r["signups"] += 1
        r["active"] += int(bool(video))
        if plan and status in PAYING:
            r["paying"] += 1
            r["mrr_eur"] += prices.get(plan, 0.0)
    order = sorted(rows.items(), key=lambda kv: (kv[0][0], -kv[1]["visitors"], -kv[1]["signups"]))
    return [{"day": d, "key": k, **v} for (d, k), v in order]
