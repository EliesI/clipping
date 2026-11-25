"""Notifications de pilotage sur Telegram (CF_TELEGRAM_*) : inscriptions et abonnements (nouveau, renouvelé, changé,
résilié, terminé, paiement refusé), packs achetés. Mises de côté pendant la transaction et envoyées une fois celle-ci
validée, dans un fil à part : une requête annulée n'envoie rien et aucune requête n'attend Telegram."""
import logging
import threading

from sqlalchemy import event, func, select
from sqlalchemy.orm import Session

from clipfactory import alerts
from clipfactory.db.models import Affiliate, AppUser, Referral, Subscription

log = logging.getLogger("clipfactory.pilotage")
_KEY = "pilotage"
PLAN_NAMES = {"decouverte": "Découverte", "clippeur": "Clippeur", "pro": "Pro"}


def notify(s: Session, text: str) -> None:
    s.info.setdefault(_KEY, []).append(text)


def _send(texts: list[str]) -> None:
    for text in texts:
        try:
            alerts.telegram(text)
        except Exception:
            log.exception("notification de pilotage")


@event.listens_for(Session, "after_commit")
def _after_commit(s: Session) -> None:
    texts = s.info.pop(_KEY, None)
    if texts:
        _start(texts)


def _start(texts: list[str]) -> None:
    threading.Thread(target=_send, args=(texts,), daemon=True, name="pilotage").start()


@event.listens_for(Session, "after_soft_rollback")
def _after_rollback(s: Session, previous) -> None:
    if previous.parent is None:          # annulation de la transaction entière (pas d'un point de sauvegarde)
        s.info.pop(_KEY, None)


def _plan(plan: str | None) -> str:
    return PLAN_NAMES.get(plan or "", plan or "?")


def _euros(cents) -> str:
    return f"{(cents or 0) / 100:.2f} €".replace(".", ",")


def _who(user: AppUser | None) -> str:
    return f"@{user.username} ({user.email})" if user else "compte inconnu"


def _counts(s: Session) -> tuple[int, int]:
    """(inscrits, abonnés actifs), comptes internes exclus."""
    users = s.scalar(select(func.count()).select_from(AppUser).where(AppUser.exclude_from_stats.is_(False)))
    subs = s.scalar(select(func.count()).select_from(Subscription).join(AppUser, AppUser.id == Subscription.user_id)
                    .where(Subscription.status == "active", AppUser.exclude_from_stats.is_(False)))
    return users or 0, subs or 0


def youtube_refused(s: Session, user: AppUser, url: str) -> None:
    notify(s, f"🚫 Lien YouTube refusé (YouTube indisponible) : {_who(user)}\n{url}")


def signup(s: Session, user: AppUser, method: str) -> None:
    s.flush()
    users, _ = _counts(s)
    lines = [f"🎉 Nouvel inscrit n° {users} : {_who(user)}", f"via {method}, langue {user.locale}"]
    if user.signup_source or user.signup_campaign:
        lines.append("source : " + " / ".join(x for x in [user.signup_source, user.signup_campaign] if x))
    slug = s.scalar(select(Affiliate.slug).join(Referral, Referral.affiliate_id == Affiliate.id)
                    .where(Referral.user_id == user.id))
    if slug:
        lines.append(f"affilié : {slug}")
    notify(s, "\n".join(lines))


def subscription(s: Session, user_id: int, title: str, detail: str = "") -> None:
    s.flush()
    _, subs = _counts(s)
    text = f"{title} : {_who(s.get(AppUser, user_id))}"
    notify(s, "\n".join(x for x in [text, detail, f"abonnés actifs : {subs}"] if x))
