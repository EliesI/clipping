"""Tarification de l'écran de choix : 1 clip = 6 crédits ; recherche des moments (pré-analyse) incluse dans la formule
jusqu'à un forfait d'heures par période, puis 1 crédit par tranche de 2 minutes commencée."""
import math
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from clipfactory.db.models import AppUser, Subscription, Video, VideoState
from clipfactory.landing import load_landing
from clipfactory.queue import utcnow
from clipfactory.settings import get_settings

CLIP_CREDITS = 6
OVERAGE_S_PER_CREDIT = 120
UNLIMITED_S = 10**9


def _period(s: Session, user: AppUser) -> tuple[Subscription | None, object]:
    sub = s.scalar(select(Subscription).where(Subscription.user_id == user.id))
    active = sub is not None and sub.status in ("active", "past_due")
    end = sub.current_period_end if active and sub.current_period_end else utcnow()
    return (sub if active else None), end - timedelta(days=30)        # début de période (≈ un mois avant la fin)


def preanalysis_quota_s(s: Session, user: AppUser) -> int:
    if user.unlimited:
        return UNLIMITED_S
    sub, _ = _period(s, user)
    if sub is None:
        return 0
    plans = {p.key: p for p in load_landing(get_settings().config_dir).plans}
    plan = plans.get(sub.plan)
    return int(plan.preanalysis_h * 3600) if plan else 0


def preanalysis_used_s(s: Session, user: AppUser) -> int:
    _, start = _period(s, user)
    # recherche échouée ou sans moment : remboursée, ses heures aussi
    return int(s.scalar(select(func.coalesce(func.sum(Video.preanalysis_s), 0))
                        .where(Video.owner_id == user.id, Video.created_at >= start,
                               Video.state.not_in((VideoState.FAILED, VideoState.NO_CLIPS)))))


def preanalysis_left_s(s: Session, user: AppUser) -> int:
    return max(0, preanalysis_quota_s(s, user) - preanalysis_used_s(s, user))


def preanalysis_cost(s: Session, user: AppUser, seconds: float) -> tuple[int, int]:
    """(secondes prises sur le forfait, crédits à réserver pour le reste)."""
    seconds = int(math.ceil(seconds))
    included = min(seconds, preanalysis_left_s(s, user))
    over = seconds - included
    return included, math.ceil(over / OVERAGE_S_PER_CREDIT) if over > 0 else 0
