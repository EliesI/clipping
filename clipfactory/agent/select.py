"""Choix des moments à clipper, sélection finale variée et créneaux de publication."""
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo


def _chevauchement(a, b) -> float:
    """Part de chevauchement par rapport au plus court des deux moments."""
    inter = min(a.end_s, b.end_s) - max(a.start_s, b.start_s)
    court = min(a.end_s - a.start_s, b.end_s - b.start_s)
    return inter / court if court > 0 and inter > 0 else 0.0


def pick_moments(proposals: list, span: tuple[float, float], k: int) -> list[int]:
    """Ids des `k` propositions de meilleur score dont le milieu tombe dans `span`, sans chevauchement de plus de 50 %."""
    debut, fin = span
    dans = [p for p in proposals if debut <= (p.start_s + p.end_s) / 2 <= fin]
    choisis: list = []
    for p in sorted(dans, key=lambda p: p.score, reverse=True):
        if len(choisis) >= k:
            break
        if all(_chevauchement(p, q) <= 0.5 for q in choisis):
            choisis.append(p)
    return [p.id for p in choisis]


@dataclass
class Candidate:
    clip_id: int
    vod: str
    streamer: str
    score: float


def final_pick(cands: list[Candidate], n: int, max_per_vod: int) -> list[Candidate]:
    """Ordre de publication : meilleurs scores, `max_per_vod` par rediffusion, sans deux streamers consécutifs si possible."""
    restants: list[Candidate] = []
    par_vod: dict[str, int] = {}
    for cand in sorted(cands, key=lambda x: x.score, reverse=True):
        if par_vod.get(cand.vod, 0) < max_per_vod:
            par_vod[cand.vod] = par_vod.get(cand.vod, 0) + 1
            restants.append(cand)
    choisis: list[Candidate] = []
    while len(choisis) < n and restants:
        autre = next((x for x in restants if not choisis or x.streamer != choisis[-1].streamer), restants[0])
        restants.remove(autre)
        choisis.append(autre)
    return choisis


def slots(start: datetime, n: int, times: list[str], tz: str, not_before: datetime) -> list[datetime]:
    """`n` créneaux (UTC) aux heures locales `times`, jour par jour depuis `start`, strictement après `not_before`."""
    zone = ZoneInfo(tz)
    jour = start.astimezone(zone).date()
    heures = sorted(time.fromisoformat(t) for t in times)
    out: list[datetime] = []
    while len(out) < n:
        for h in heures:
            dt = datetime.combine(jour, h, tzinfo=zone).astimezone(timezone.utc)
            if dt > not_before and len(out) < n:
                out.append(dt)
        jour += timedelta(days=1)
    return out
