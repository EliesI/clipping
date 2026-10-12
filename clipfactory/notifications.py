"""E-mails déclenchés par le compte, le pipeline et les crédits (spec D4 §4) : « bienvenue » (à la confirmation de
l'adresse), « clips prêts » (une fois par vidéo courte ou par lot de passages, désactivable), « moments prêts » (fin
de la pré-analyse) et « solde bas » (clips ou minutes d'analyse du mois sous 10 % du quota, une fois par période
d'abonnement)."""
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from clipfactory import mailer, quantities, site_links
from clipfactory.db.models import (AppUser, Clip, ClipState, CreditBalance, CreditEntry, CreditKind, Subscription, Video,
                                   VideoState)

LOW_RATIO = 0.10
# vidéo arrivée au bout de son traitement (un passage dans cet état ne bloque plus l'e-mail de son lot)
FINAL = (VideoState.DONE, VideoState.FAILED, VideoState.NO_CLIPS, VideoState.DUPLICATE)


def email_confirmed(s: Session, user: AppUser) -> bool:
    """Adresse confirmée (lien reçu, Google, administrateur) : la première fois seulement, e-mail de bienvenue."""
    if user.email_verified_at is not None:
        return False
    user.email_verified_at = datetime.now(timezone.utc)
    mailer.queue(s, user.email, "welcome", user.locale, username=user.username,
                 link=site_links.link("clips", user.locale, ajouter="1"))
    return True


def clips_ready(s: Session, video: Video) -> bool:
    """Vidéo terminée : marquée « notifiée » dans tous les cas (un nouveau rendu ne renvoie rien), e-mail si le compte
    le veut et qu'au moins un clip n'est pas rejeté."""
    if video.notified_at is not None or video.owner_id is None:
        return False
    video.notified_at = datetime.now(timezone.utc)
    owner = s.get(AppUser, video.owner_id)
    n = s.scalar(select(func.count()).select_from(Clip)
                 .where(Clip.video_id == video.id, Clip.state != ClipState.AUTO_REJECTED))
    if not owner.notify_clips_ready or n == 0:
        return False
    mailer.queue(s, owner.email, "clips_ready", owner.locale, username=owner.username, title=video.title or "—",
                 count=n, link=site_links.link("clips", owner.locale),
                 settings_link=site_links.link("settings", owner.locale, onglet="notifications"))
    return True


def video_finished(s: Session, video: Video) -> bool:
    """Vidéo arrivée à un état final : source courte → « clips prêts » comme avant ; passage → un seul e-mail pour
    tout le lot, quand tous les passages de la vidéo d'origine sont finis. Le verrou de la vidéo d'origine
    sérialise deux passages qui finissent ensemble : l'e-mail ne part qu'une fois."""
    if video.parent_id is None:
        if video.state == VideoState.DONE and not video.passage:   # passage orphelin (origine supprimée) : rien
            return clips_ready(s, video)
        video.notified_at = video.notified_at or datetime.now(timezone.utc)
        return False
    video.notified_at = video.notified_at or datetime.now(timezone.utc)
    # FOR NO KEY UPDATE : le passage modifié tient déjà un verrou de clé sur sa vidéo d'origine (clé étrangère) ;
    # un FOR UPDATE complet s'y heurterait et deux passages finissant ensemble s'interbloqueraient
    parent = s.get(Video, video.parent_id, with_for_update={"key_share": True}, populate_existing=True)
    if parent is None or parent.notified_at is not None:
        return False
    s.flush()
    kids = s.scalars(select(Video).where(Video.parent_id == parent.id)).all()
    if any(k.state not in FINAL for k in kids):
        return False
    parent.notified_at = datetime.now(timezone.utc)
    owner = s.get(AppUser, parent.owner_id) if parent.owner_id is not None else None
    n = s.scalar(select(func.count()).select_from(Clip).where(
        Clip.video_id.in_([k.id for k in kids]), Clip.state.not_in((ClipState.AUTO_REJECTED, ClipState.ANALYZING))))
    if owner is None or not owner.notify_clips_ready or n == 0:
        return False
    mailer.queue(s, owner.email, "clips_ready", owner.locale, username=owner.username, title=parent.title or "—",
                 count=n, link=site_links.link("clips", owner.locale),
                 settings_link=site_links.link("settings", owner.locale, onglet="notifications"))
    return True


def moments_ready(s: Session, video: Video, count: int) -> bool:
    """Pré-analyse terminée avec des propositions : lien direct vers l'écran de choix (même réglage que « clips
    prêts »)."""
    if video.owner_id is None or count == 0:
        return False
    owner = s.get(AppUser, video.owner_id)
    if owner is None or not owner.notify_clips_ready:
        return False
    mailer.queue(s, owner.email, "moments_ready", owner.locale, username=owner.username, title=video.title or "—",
                 count=count, link=site_links.link("moments", owner.locale, {"video_id": video.id}),
                 settings_link=site_links.link("settings", owner.locale, onglet="notifications"))
    return True


def monthly_quota(s: Session, user_id: int, unit: str = "clips") -> int:
    """Quota de la période d'une unité : octrois du mois depuis sa dernière remise à zéro (renouvellement + formules
    supérieures)."""
    last_reset = s.scalar(select(func.max(CreditEntry.id)).where(
        CreditEntry.user_id == user_id, CreditEntry.unit == unit, CreditEntry.kind == CreditKind.EXPIRE_MONTHLY))
    q = select(func.coalesce(func.sum(CreditEntry.delta), 0)).where(
        CreditEntry.user_id == user_id, CreditEntry.unit == unit, CreditEntry.kind == CreditKind.GRANT_MONTHLY)
    if last_reset is not None:
        q = q.where(CreditEntry.id > last_reset)
    return int(s.scalar(q))


def _date(d: datetime, locale: str) -> str:
    return d.strftime("%d/%m/%Y") if locale != "en" else d.strftime("%Y-%m-%d")


def low_credits(s: Session, user_id: int) -> bool:
    """« Solde bas » : clips ou minutes d'analyse du mois sous 10 % du quota, une fois par période d'abonnement."""
    sub = s.scalar(select(Subscription).where(Subscription.user_id == user_id))
    if sub is None or sub.status != "active" or sub.current_period_end is None \
            or sub.low_credits_period_end == sub.current_period_end:
        return False
    bal = s.get(CreditBalance, user_id)
    if bal is None:
        return False
    quotas = {"clips": monthly_quota(s, user_id, "clips"), "minutes": monthly_quota(s, user_id, "minutes")}
    left = {"clips": bal.monthly, "minutes": bal.minutes_monthly}
    if not any(q > 0 and left[u] < LOW_RATIO * q for u, q in quotas.items()):
        return False
    sub.low_credits_period_end = sub.current_period_end
    user = s.get(AppUser, user_id)
    mailer.queue(s, user.email, "low_credits", user.locale, username=user.username,
                 remaining=quantities.both(left["clips"], left["minutes"], user.locale),
                 quota=quantities.both(quotas["clips"], quotas["minutes"], user.locale),
                 pack=quantities.both(bal.pack, bal.minutes_pack, user.locale),
                 renew_date=_date(sub.current_period_end, user.locale), link=site_links.link("billing", user.locale))
    return True
