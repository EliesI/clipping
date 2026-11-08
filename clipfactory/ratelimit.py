"""Limites de débit en base (spec D4 §6) : compteurs par adresse IP et par compte sur une fenêtre glissante ;
au-delà, 429 avec Retry-After. Une ligne `rate_hit` par action comptée, purgée après un jour.

L'adresse IP réelle : derrière Caddy puis le relais /backend de Next, la connexion vient du réseau privé de Docker et
le client est le premier `X-Forwarded-For` (Caddy remplace celui qu'envoie le client). Une connexion directe depuis
une adresse publique garde son adresse : son en-tête est ignoré. Hors prod, les seaux par IP ne limitent pas les
adresses privées (navigateurs des tests de bout en bout, Lighthouse)."""
import ipaddress
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from clipfactory.db.models import RateHit
from clipfactory.settings import get_settings

MESSAGE = "Trop de tentatives, réessaie dans quelques minutes"


@dataclass(frozen=True)
class Limit:
    max: int
    window: timedelta


_H, _M = timedelta(hours=1), timedelta(minutes=1)
LIMITS: dict[str, Limit] = {
    "signup_ip": Limit(5, _H),
    "login_ip": Limit(30, 15 * _M),
    "google_start_ip": Limit(30, 15 * _M),       # connexion avec Google : départ vers Google
    "tiktok_start_ip": Limit(30, 15 * _M),       # connexion d'un compte TikTok : départ vers TikTok
    "google_callback_ip": Limit(30, 15 * _M),    # et retour
    "forgot_ip": Limit(5, _H),
    "forgot_email": Limit(3, _H),
    "reset_ip": Limit(10, _H),
    "verify_ip": Limit(20, _H),
    "resend_user": Limit(3, _H),
    "feedback_user": Limit(10, _H),
    "username_ip": Limit(60, _M),
    "csp_ip": Limit(60, _M),                      # rapports de violation CSP (POST /csp-report)
    "video_user": Limit(30, _H),
    "video_ip": Limit(60, _H),
    "probe_user": Limit(60, _H),
    "upload_user": Limit(30, _H),                 # début d'un envoi de fichier (POST /me/uploads)
    "password_change_user": Limit(5, 15 * _M),    # échecs seulement (record à chaque mauvais mot de passe)
    "account_delete_user": Limit(5, 15 * _M),     # idem
    "caption_user": Limit(30, 24 * _H),           # descriptions TikTok générées par Claude (bouton du clip)
    "affiliate_click_ip": Limit(30, _H),          # clics comptés sur les liens d'affiliation (au-delà : ignorés)
    "visit_ip": Limit(600, _H),
    "caption_link_ip": Limit(60, _H),             # page publique « copier la description » d'un brouillon TikTok                   # pages comptées par la mesure d'audience (au-delà : ignorées)
}


def _is_prod() -> bool:
    return get_settings().env == "prod"


# Réseaux de confiance : Docker et boucle locale. Pas `ip.is_private` : il inclut les plages de documentation.
_PRIVATE = tuple(ipaddress.ip_network(n) for n in (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "127.0.0.0/8", "169.254.0.0/16", "::1/128", "fc00::/7",
    "fe80::/10"))


def _private(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    return any(ip.version == n.version and ip in n for n in _PRIVATE)


def client_ip(request: Request) -> str:
    peer = request.client.host if request.client else ""
    if _private(peer):
        first = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        if first:
            try:
                return str(ipaddress.ip_address(first))
            except ValueError:
                pass
    return peer or "inconnue"


def _exempt(bucket: str, key: str) -> bool:
    return bucket.endswith("_ip") and not _is_prod() and _private(key)


def over(s: Session, bucket: str, key: str) -> bool:
    limit = LIMITS[bucket]
    if _exempt(bucket, key):
        return False
    since = datetime.now(timezone.utc) - limit.window
    n = s.scalar(select(func.count()).select_from(RateHit)
                 .where(RateHit.bucket == bucket, RateHit.key == key, RateHit.at > since))
    return n >= limit.max


def remaining(s: Session, bucket: str, key: str) -> int:
    limit = LIMITS[bucket]
    since = datetime.now(timezone.utc) - limit.window
    n = s.scalar(select(func.count()).select_from(RateHit)
                 .where(RateHit.bucket == bucket, RateHit.key == key, RateHit.at > since))
    return max(limit.max - n, 0)


def record(s: Session, bucket: str, key: str) -> None:
    s.add(RateHit(bucket=bucket, key=key))
    s.flush()


def clear(s: Session, bucket: str, key: str) -> None:
    s.execute(delete(RateHit).where(RateHit.bucket == bucket, RateHit.key == key))


def too_many(bucket: str) -> HTTPException:
    seconds = int(LIMITS[bucket].window.total_seconds())
    return HTTPException(429, {"code": "rate_limited", "message": MESSAGE}, headers={"Retry-After": str(seconds)})


def enforce(s: Session, bucket: str, key: str) -> None:
    """À appeler en tête de route : refuse au-delà de la limite, sinon compte l'action et valide tout de suite (une
    erreur levée ensuite par la route n'efface pas le comptage)."""
    if over(s, bucket, key):
        raise too_many(bucket)
    record(s, bucket, key)
    s.commit()


def purge(s: Session, older_than: timedelta = timedelta(days=1)) -> int:
    cutoff = datetime.now(timezone.utc) - older_than
    return s.execute(delete(RateHit).where(RateHit.at < cutoff)).rowcount
