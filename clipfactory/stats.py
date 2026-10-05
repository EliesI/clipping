"""Indicateurs de pilotage du choix des clips (`clip stats`), lus dans le journal `feedback_event` ; comptes exclus
(`exclude_from_stats`) retirés.

- B, mauvais moments : taux de cochage des propositions (global, par rang, cochées d'office laissées), clips livrés
  jamais ouverts ni téléchargés après 7 jours ;
- A, moments ratés : plages ajoutées à la main pour 10 propositions, part des écrans avec un ajout ;
- C, mauvaise coupe : part des clips retouchés, décalage du début et de la fin (signé, en secondes).
Chaque chiffre vient avec le nombre de comptes et de vidéos derrière lui (taille de l'échantillon)."""
import json
from datetime import datetime, timedelta, timezone
from statistics import mean, median

from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.db.models import AppUser, FeedbackEvent

ALL = "toutes"
BUCKETS = (("1-3", 1, 3), ("4-6", 4, 6), ("7+", 7, 10**6))


def _rate(n: float, d: float) -> float:
    return n / d if d else 0.0


def _compute(events: list[FeedbackEvent], now: datetime) -> dict:
    screens = [e for e in events if e.kind == "choice_made"]
    props = [p for e in screens for p in e.data.get("proposals", [])]
    checked = [p for p in props if p.get("checked")]
    pre = [p for p in props if p.get("prechecked")]
    manual = sum(len(e.data.get("manual", [])) for e in screens)
    by_rank = {}
    for name, lo, hi in BUCKETS:
        bucket = [p for p in props if lo <= p.get("rank", 0) <= hi]
        by_rank[name] = _rate(sum(1 for p in bucket if p.get("checked")), len(bucket))
    ready = [e for e in events if e.kind == "clip_ready"]
    ready_ids = {e.clip_id for e in ready if e.clip_id is not None}
    # un clip livré compte une fois (une retouche rendue repasse par la QA) ; sans clip (supprimé) : chaque livraison
    n_ready = len(ready_ids) + sum(1 for e in ready if e.clip_id is None)
    used = {e.clip_id for e in events if e.kind in ("clip_viewed", "clip_downloaded") and e.clip_id is not None}
    downloaded = {e.clip_id for e in events if e.kind == "clip_downloaded" and e.clip_id is not None}
    viewed = {e.clip_id for e in events if e.kind == "clip_viewed" and e.clip_id is not None}
    old = {e.clip_id for e in ready if e.clip_id is not None and now - e.at > timedelta(days=7)}
    edits = [e for e in events if e.kind == "clip_edited" and e.data.get("render_n", 1) == 1]
    edited_ids = {e.clip_id for e in edits if e.clip_id is not None} & ready_ids
    starts = [e.data.get("start_delta_s", 0) for e in edits]
    ends = [e.data.get("end_delta_s", 0) for e in edits]
    return {
        "proposals": len(props), "screens": len(screens),
        "checked_rate": _rate(len(checked), len(props)), "checked_rate_by_rank": by_rank,
        "prechecked_unchecked_rate": _rate(sum(1 for p in pre if not p.get("checked")), len(pre)),
        "manual": manual, "manual_per_10": _rate(10 * manual, len(props)),
        "screens_with_manual_rate": _rate(sum(1 for e in screens if e.data.get("manual")), len(screens)),
        "clips_ready": n_ready,
        "downloaded_rate": _rate(len(ready_ids & downloaded), len(ready_ids)),
        "viewed_rate": _rate(len(ready_ids & viewed), len(ready_ids)),
        "never_used_7d_rate": _rate(len(old - used), len(old)),
        "edited": len(edits),
        "edited_rate": _rate(len(edited_ids), len(ready_ids)) if ready_ids else _rate(len(edits), n_ready),
        "start_delta_median": median(starts) if starts else 0.0, "start_delta_mean": mean(starts) if starts else 0.0,
        "end_delta_median": median(ends) if ends else 0.0, "end_delta_mean": mean(ends) if ends else 0.0,
        "users": len({e.user_id for e in events}), "videos": len({e.video_id for e in events if e.video_id}),
    }


def compute(s: Session, since: datetime) -> dict[str, dict]:
    """Indicateurs depuis `since` : clé « toutes » (ensemble) et une clé par version de l'algorithme (événements
    qui la portent : écrans de choix et clips livrés)."""
    events = s.scalars(select(FeedbackEvent).join(AppUser, AppUser.id == FeedbackEvent.user_id)
                       .where(FeedbackEvent.at >= since, AppUser.exclude_from_stats.is_(False))
                       .order_by(FeedbackEvent.id)).all()
    now = datetime.now(timezone.utc)
    out = {ALL: _compute(events, now)}
    # lectures, téléchargements et retouches : rattachés à la version qui a livré leur clip
    algo_of_clip = {e.clip_id: e.algo for e in events if e.kind == "clip_ready" and e.clip_id is not None and e.algo}
    version = lambda e: e.algo or algo_of_clip.get(e.clip_id)  # noqa: E731
    for algo in sorted({v for v in map(version, events) if v}):
        out[algo] = _compute([e for e in events if version(e) == algo], now)
    return out


def _pct(x: float) -> str:
    return f"{100 * x:.0f} %"


def render_text(res: dict[str, dict]) -> str:
    lines = []
    for key, st in res.items():
        lines += [f"== {key} ({st['users']} comptes, {st['videos']} vidéos)",
                  f"B  propositions cochées : {_pct(st['checked_rate'])} sur {st['proposals']} "
                  f"(rang 1-3 {_pct(st['checked_rate_by_rank']['1-3'])}, 4-6 {_pct(st['checked_rate_by_rank']['4-6'])}, "
                  f"7+ {_pct(st['checked_rate_by_rank']['7+'])}) ; cochées d'office laissées "
                  f"{_pct(st['prechecked_unchecked_rate'])}",
                  f"B  clips livrés : {st['clips_ready']} ; téléchargés {_pct(st['downloaded_rate'])}, ouverts "
                  f"{_pct(st['viewed_rate'])}, jamais utilisés après 7 j {_pct(st['never_used_7d_rate'])}",
                  f"A  ajouts à la main : {st['manual_per_10']:.1f} pour 10 propositions ; écrans avec un ajout "
                  f"{_pct(st['screens_with_manual_rate'])} (sur {st['screens']})",
                  f"C  clips retouchés : {_pct(st['edited_rate'])} ; début {st['start_delta_median']:+.1f} s "
                  f"(médiane), fin {st['end_delta_median']:+.1f} s", ""]
    return "\n".join(lines)


def render_json(res: dict[str, dict]) -> str:
    return json.dumps(res, ensure_ascii=False, indent=2)
