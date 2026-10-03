"""Banc de test : la détection (en aveugle) retrouve-t-elle les instants clippés par les spectateurs ?"""
from dataclasses import dataclass, field

from clipfactory.moments.detect import Detection
from clipfactory.moments.twitch_api import ClipGroup


@dataclass
class VodScore:
    vod_id: str
    login: str
    hours: float
    recall_views: float | None
    recall_count: float | None
    recall_prechecked: float | None
    per_hour: float
    prechecked_per_hour: float
    brain_eur: float
    missing: list[str] = field(default_factory=list)


def _found(g: ClipGroup, props, margin: float) -> bool:
    return any(p.start - margin <= g.t <= p.end + margin for p in props)


def score_vod(vod_id: str, login: str, det: Detection, reference: list[ClipGroup], margin_s: float = 30) -> VodScore:
    hours = det.duration_s / 3600
    pre = [p for p in det.proposals if p.prechecked]
    total_views = sum(g.views for g in reference)
    if reference:
        rv = sum(g.views for g in reference if _found(g, det.proposals, margin_s)) / total_views if total_views else None
        rc = sum(_found(g, det.proposals, margin_s) for g in reference) / len(reference)
        rp = sum(g.views for g in reference if _found(g, pre, margin_s)) / total_views if total_views else None
    else:
        rv = rc = rp = None
    return VodScore(vod_id, login, round(hours, 2), rv, rc, rp, round(len(det.proposals) / hours, 1),
                    round(len(pre) / hours, 1), round(det.brain_eur, 3), det.missing)


def _mean(scores: list[VodScore], key: str) -> float | None:
    vals = [(getattr(s, key), s.hours) for s in scores if getattr(s, key) is not None]
    hours = sum(h for _, h in vals)
    return round(sum(v * h for v, h in vals) / hours, 3) if hours else None


def summary(scores: list[VodScore]) -> dict:
    hours = sum(s.hours for s in scores)
    return {"rediffs": len(scores), "heures": round(hours, 1),
            "recall_views": _mean(scores, "recall_views"), "recall_count": _mean(scores, "recall_count"),
            "recall_prechecked": _mean(scores, "recall_prechecked"),
            "per_hour": _mean(scores, "per_hour"), "prechecked_per_hour": _mean(scores, "prechecked_per_hour"),
            "brain_eur": round(sum(s.brain_eur for s in scores), 2)}


LABELS = {"recall_views": ("rappel (vues)", True), "recall_count": ("rappel (clips)", True),
          "recall_prechecked": ("rappel pré-cochés", True), "per_hour": ("moments/heure", False),
          "prechecked_per_hour": ("pré-cochés/heure", False)}


def diff(current: dict, previous: dict | None) -> list[str]:
    if not previous:
        return []
    out = []
    for key, (label, pct) in LABELS.items():
        a, b = previous.get(key), current.get(key)
        if a is None or b is None or a == b:
            continue
        out.append(f"{label} : {a:.0%} → {b:.0%}" if pct else f"{label} : {a:.1f} → {b:.1f}")
    return out
