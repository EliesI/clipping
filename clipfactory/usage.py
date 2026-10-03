"""Tableaux de `clip usage` : par vidéo d'un compte (minutes, crédits, clips, temps GPU, coûts), ou par compte."""
from datetime import date, datetime, time, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from clipfactory.db.models import GPU_KINDS, AppUser, Clip, ClipState, CreditEntry, UsageCost, Video

TOTAL_KEYS = ("minutes", "reserved", "refunded", "unlimited", "clips", "gpu_s", "gpu_eur", "brain_eur", "total_eur")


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
    gpu_kinds = [k.value for k in GPU_KINDS]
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
            "state": v.state, "minutes": v.credits_reserved, "reserved": -entries.get("reserve", 0),
            "refunded": entries.get("refund", 0), "unlimited": -entries.get("usage_unlimited", 0),
            "clips": clips.get(v.id, 0), "gpu_s": round(gpu_s, 1), "gpu_eur": round(gpu_eur, 4),
            "brain_eur": round(brain_eur, 4), "total_eur": round(gpu_eur + brain_eur, 4)})
    return rows


def totals(rows: list[dict]) -> dict:
    return {k: round(sum(r[k] for r in rows), 4) for k in TOTAL_KEYS}


def account_rows(s: Session, since: date | None = None) -> list[dict]:
    out = []
    for u in s.scalars(select(AppUser).order_by(AppUser.id)):
        rows = video_rows(s, u.id, since)
        # le drapeau « sans limite » du compte prime sur la clé `unlimited` (minutes) des totaux
        out.append({"email": u.email, "videos": len(rows), **totals(rows), "unlimited": u.unlimited})
    return out
