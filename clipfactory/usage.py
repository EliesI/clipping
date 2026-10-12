"""Tableaux de `clip usage` : par vidéo d'un compte (minutes d'analyse, soldes débités, clips, temps GPU, coûts), ou par
compte."""
from datetime import date, datetime, time, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from clipfactory.db.models import GPU_BILLED_KINDS, AppUser, Clip, ClipState, CreditEntry, UsageCost, Video

TOTAL_KEYS = ("minutes", "reserved", "refunded", "unlimited_minutes", "clips", "gpu_s", "gpu_eur", "brain_eur", "total_eur")


def video_rows(s: Session, user_id: int, since: date | None = None) -> list[dict]:
    q = select(Video).where(Video.owner_id == user_id)
    if since is not None:
        q = q.where(Video.created_at >= datetime.combine(since, time.min, tzinfo=timezone.utc))
    videos = s.scalars(q.order_by(Video.id)).all()
    ids = [v.id for v in videos]
    if not ids:
        return []
    ledger: dict[int, dict[str, int]] = {}
    for vid, kind, total in s.execute(select(CreditEntry.video_id, CreditEntry.kind, func.sum(CreditEntry.delta))
                                      .where(CreditEntry.video_id.in_(ids))
                                      .group_by(CreditEntry.video_id, CreditEntry.kind)):
        ledger.setdefault(vid, {})[kind] = int(total)
    clips = dict(s.execute(select(Clip.video_id, func.count()).where(
        Clip.video_id.in_(ids), Clip.state != ClipState.AUTO_REJECTED).group_by(Clip.video_id)).all())
    gpu_kinds = [k.value for k in GPU_BILLED_KINDS]
    costs: dict[int, tuple[float, float, float]] = {}
    for vid, gpu_ms, gpu_eur, brain_eur in s.execute(
            select(UsageCost.video_id,
                   func.coalesce(func.sum(UsageCost.duration_ms).filter(UsageCost.kind.in_(gpu_kinds)), 0),
                   func.sum(UsageCost.gpu_eur), func.sum(UsageCost.brain_eur))
            .where(UsageCost.video_id.in_(ids)).group_by(UsageCost.video_id)):
        costs[vid] = (int(gpu_ms) / 1000, float(gpu_eur or 0), float(brain_eur or 0))
    rows = []
    for v in videos:
        entries, (gpu_s, gpu_eur, brain_eur) = ledger.get(v.id, {}), costs.get(v.id, (0.0, 0.0, 0.0))
        rows.append({
            "video_id": v.id, "title": v.title or v.url or "", "created_at": v.created_at.isoformat(),
            "state": v.state, "minutes": v.minutes_reserved, "reserved": -entries.get("reserve", 0),
            "refunded": entries.get("refund", 0), "unlimited_minutes": -entries.get("usage_unlimited", 0),
            "clips": clips.get(v.id, 0), "gpu_s": round(gpu_s, 1), "gpu_eur": round(gpu_eur, 4),
            "brain_eur": round(brain_eur, 4), "total_eur": round(gpu_eur + brain_eur, 4)})
    return rows


def totals(rows: list[dict]) -> dict:
    return {k: round(sum(r[k] for r in rows), 4) for k in TOTAL_KEYS}


def account_rows(s: Session, since: date | None = None) -> list[dict]:
    out = []
    for u in s.scalars(select(AppUser).order_by(AppUser.id)):
        rows = video_rows(s, u.id, since)
        out.append({"email": u.email, "is_unlimited": u.unlimited, "videos": len(rows), **totals(rows)})
    return out


def margin_rows(s: Session, days: int = 30) -> list[dict]:
    """Marge réelle par formule sur les `days` derniers jours : chiffre d'affaires des abonnés en cours (prix de
    config/landing.yaml, au prorata de la période) et coût de production réel de leurs vidéos (usage_cost). Comptes
    de test (`exclude_from_stats`) et sans limite écartés."""
    from datetime import timedelta

    from clipfactory.db.models import Subscription
    from clipfactory.landing import load_landing
    from clipfactory.settings import get_settings

    prices = {p.key: p.price_eur for p in load_landing(get_settings().config_dir).plans}
    since = datetime.now(timezone.utc) - timedelta(days=days)
    subs = s.execute(select(Subscription.user_id, Subscription.plan).join(AppUser, AppUser.id == Subscription.user_id)
                     .where(Subscription.status.in_(("active", "past_due")), Subscription.plan.is_not(None),
                            AppUser.exclude_from_stats.is_(False), AppUser.unlimited.is_(False))).all()
    plan_of = {uid: plan for uid, plan in subs}
    costs: dict[int, float] = {}
    if plan_of:
        for uid, eur in s.execute(select(Video.owner_id, func.sum(UsageCost.gpu_eur + UsageCost.brain_eur))
                                  .join(Video, Video.id == UsageCost.video_id)
                                  .where(Video.owner_id.in_(plan_of), UsageCost.created_at >= since)
                                  .group_by(Video.owner_id)):
            costs[uid] = float(eur or 0)
    rows = []
    for plan, price in prices.items():
        users = [u for u, p in plan_of.items() if p == plan]
        revenue = price * len(users) * days / 30
        cost = sum(costs.get(u, 0.0) for u in users)
        worst = max((costs.get(u, 0.0) for u in users), default=0.0)
        rows.append({"plan": plan, "subscribers": len(users), "revenue_eur": round(revenue, 2),
                     "cost_eur": round(cost, 2), "margin": round(1 - cost / revenue, 3) if revenue else None,
                     "worst_user_margin": round(1 - worst / (price * days / 30), 3) if users else None})
    return rows
