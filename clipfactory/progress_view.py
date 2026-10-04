"""Avancement affiché sur le site (E3) : étape de chaque clip d'un lot, déduite des tâches en base, et temps restant
estimé à partir des durées réellement mesurées (`usage_cost`). Aucune donnée venant des workers en phase 1."""
import math
import time
from datetime import datetime, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from clipfactory.db.models import OPEN_TASK_STATES, Clip, ClipState, Task, TaskState, UsageCost, Video, VideoState
from clipfactory.notifications import FINAL
from clipfactory.settings import get_settings

# chaîne des tâches d'un clip, dans l'ordre ; étape affichée de chacune
CHAIN = ["ingest", "transcribe", "select", "metadata", "refine", "analyze", "render", "qa"]
STEP_OF = {"ingest": "download", "ingest_remote": "download", "transcribe": "transcribe", "select": "choose",
           "metadata": "choose", "refine": "choose", "analyze": "crop", "render": "render", "qa": "check"}
# durées par défaut (secondes, mesurées en prod le 2026-10-04) tant que l'historique est vide
DEFAULT_S = {"ingest": 80, "ingest_remote": 80, "transcribe": 11, "select": 7, "metadata": 10, "refine": 1,
             "analyze": 47, "render": 58, "qa": 15}
DEFAULT_RATE = 0.13          # pré-analyse : secondes de calcul par seconde de vidéo
CACHE_S = 600
FRESH_S = 60                 # avancement réel (phase 2) affiché s'il date de moins d'une minute
REF_ROWS = 50
_cache: dict[str, tuple[float, object]] = {}


def _cached(key: str, compute):
    hit = _cache.get(key)
    if hit is not None and time.monotonic() - hit[0] < CACHE_S:
        return hit[1]
    value = compute()
    _cache[key] = (time.monotonic(), value)
    return value


def reference_s(s: Session) -> dict[str, float]:
    """Durée moyenne de chaque type de tâche (50 dernières mesures), sinon la valeur par défaut."""
    def compute():
        refs = dict(DEFAULT_S)
        for kind in DEFAULT_S:
            # 0 ms : résultat immédiat ou échec côté GPU, pas une durée de travail
            rows = s.scalars(select(UsageCost.duration_ms).where(UsageCost.kind == kind, UsageCost.duration_ms > 0)
                             .order_by(UsageCost.id.desc()).limit(REF_ROWS)).all()
            if rows:
                refs[kind] = sum(rows) / len(rows) / 1000
        return refs
    return _cached("refs", compute)


def preanalysis_rate(s: Session) -> float:
    """Secondes de calcul par seconde de vidéo des 20 dernières pré-analyses."""
    def compute():
        rows = s.execute(select(UsageCost.duration_ms, Video.preanalysis_s).join(Video, Video.id == UsageCost.video_id)
                         .where(UsageCost.kind == "preanalyze", Video.preanalysis_s > 0)
                         .order_by(UsageCost.id.desc()).limit(20)).all()
        rates = [ms / 1000 / secs for ms, secs in rows]
        return sum(rates) / len(rates) if rates else DEFAULT_RATE
    return _cached("rate", compute)


def remaining_s(refs: dict[str, float], kind: str | None, started_at: datetime | None, now: datetime) -> float:
    """Temps restant d'un clip : fin de l'étape en cours (au moins 10 % de sa durée de référence) et étapes
    suivantes ; `kind` None : rien n'a commencé."""
    if kind is None:
        return sum(refs[k] for k in CHAIN)
    base = "ingest" if kind == "ingest_remote" else kind
    ref = refs.get(kind, refs.get(base, 0))
    elapsed = (now - started_at).total_seconds() if started_at else 0
    after = CHAIN[CHAIN.index(base) + 1:] if base in CHAIN else []
    return max(ref - elapsed, 0.1 * ref) + sum(refs[k] for k in after)


def fresh(task: Task | None, now: datetime) -> dict | None:
    """Avancement réel de la tâche s'il est récent (sinon l'estimation reste affichée)."""
    p = task.progress if task is not None and task.state == TaskState.RUNNING else None
    if not p or "at" not in p:
        return None
    try:
        at = datetime.fromisoformat(p["at"])
        age = (now - at).total_seconds()
        pct = int(p["pct"])
    except (TypeError, ValueError, KeyError):   # donnée mal formée : l'estimation reste affichée
        return None
    return {**p, "pct": pct} if -5 < age < FRESH_S else None


def _clip_state(video: Video, clips: list[Clip], tasks: list[Task], refs, now
                ) -> tuple[str, float, datetime | None, dict | None]:
    """Étape affichée, temps restant, début de l'étape et avancement réel frais d'une vidéo (un passage ou une
    source courte)."""
    if video.state in FINAL:
        ok = any(c.state not in (ClipState.AUTO_REJECTED, ClipState.ANALYZING) for c in clips)
        return ("ready" if ok else "dropped"), 0.0, None, None
    open_tasks = [t for t in tasks if t.state in OPEN_TASK_STATES]
    if not open_tasks:
        return "queued", remaining_s(refs, None, None, now), None, None
    order = lambda t: CHAIN.index("ingest" if t.kind == "ingest_remote" else t.kind) if (  # noqa: E731
        "ingest" if t.kind == "ingest_remote" else t.kind) in CHAIN else -1
    t = max(open_tasks, key=order)
    running = t.state == TaskState.RUNNING
    started = t.started_at if running else None
    done_any = any(x.state == TaskState.DONE for x in tasks)
    if not running and not done_any:
        return "queued", remaining_s(refs, None, None, now), None, None
    rest = remaining_s(refs, t.kind, started, now)
    real = fresh(t, now)
    if real is not None and real.get("step") in (t.kind, STEP_OF.get(t.kind)) and 0 < real["pct"] < 100:
        ref = refs.get(t.kind, 0)                # étape en cours : sa part restante d'après le vrai pourcentage
        rest += ref * (1 - real["pct"] / 100) - max(ref - ((now - started).total_seconds() if started else 0), 0.1 * ref)
    return STEP_OF.get(t.kind, "choose"), max(rest, 0.0), started, real


def user_progress(s: Session, user_id: int, now: datetime | None = None) -> dict:
    """Lots et recherches en cours d'un compte (format de la spec E3 §4.3)."""
    now = now or datetime.now(timezone.utc)
    refs = reference_s(s)
    # lots : vidéos d'origine dont un passage n'est pas fini, et sources courtes en cours
    kids = s.scalars(select(Video).where(Video.owner_id == user_id, Video.parent_id.is_not(None),
                                         Video.parent_id.in_(select(Video.parent_id).where(
                                             Video.owner_id == user_id, Video.state.not_in(FINAL))))
                     .order_by(Video.id)).all()
    shorts = s.scalars(select(Video).where(Video.owner_id == user_id, Video.parent_id.is_(None),
                                           Video.state.in_((VideoState.QUEUED, VideoState.PROCESSING)))
                       .order_by(Video.id)).all()
    members = kids + shorts
    ids = [v.id for v in members]
    clips = s.scalars(select(Clip).where(Clip.video_id.in_(ids))).all() if ids else []
    clip_ids = [c.id for c in clips]
    tasks = s.scalars(select(Task).where(or_(Task.video_id.in_(ids), Task.clip_id.in_(clip_ids)))).all() if ids else []
    clips_of: dict[int, list[Clip]] = {}
    for c in clips:
        clips_of.setdefault(c.video_id, []).append(c)
    video_of_clip = {c.id: c.video_id for c in clips}
    tasks_of: dict[int, list[Task]] = {}
    for t in tasks:
        vid = t.video_id if t.video_id is not None else video_of_clip.get(t.clip_id)
        tasks_of.setdefault(vid, []).append(t)
    groups: dict[int, list[Video]] = {}
    for v in members:
        groups.setdefault(v.parent_id or v.id, []).append(v)
    titles = {v.id: v.title for v in s.scalars(select(Video).where(Video.id.in_(list(groups))))} if groups else {}
    parallel = max(1, get_settings().runpod_max_inflight)
    lots = []
    for head, vids in groups.items():
        rows, left = [], 0.0
        for n, v in enumerate(vids, start=1):
            step, rest, started, real = _clip_state(v, clips_of.get(v.id, []), tasks_of.get(v.id, []), refs, now)
            left += rest
            first = next((c.id for c in clips_of.get(v.id, [])
                          if c.state not in (ClipState.AUTO_REJECTED, ClipState.ANALYZING)), None)
            row = {"video_id": v.id, "clip_id": first, "n": n, "step": step,
                   "started_at": started.isoformat() if started else None}
            if real is not None:
                row["pct"] = real["pct"]
            rows.append(row)
        lots.append({"video_id": head, "title": titles.get(head), "ready": sum(r["step"] == "ready" for r in rows),
                     "total": len(rows), "eta_s": math.ceil(left / parallel), "clips": rows})
    searches = []
    for v in s.scalars(select(Video).where(Video.owner_id == user_id, Video.state == VideoState.PREANALYZING)
                       .order_by(Video.id)):
        task = s.scalar(select(Task).where(Task.video_id == v.id, Task.kind == "preanalyze")
                        .order_by(Task.id.desc()).limit(1))
        estimated = max((v.preanalysis_s or v.duration_s or 0) * preanalysis_rate(s), 60.0)
        elapsed = (now - task.started_at).total_seconds() if task is not None and task.started_at and \
            task.state == TaskState.RUNNING else 0.0
        row = {"video_id": v.id, "title": v.title, "elapsed_s": int(elapsed),
               "eta_s": int(max(estimated - elapsed, 30)), "pct": min(95, int(100 * elapsed / estimated))}
        real = fresh(task, now)
        if real is not None:             # sous-étape réelle (clips des spectateurs, chat, son, transcription, IA)
            row["sub_step"], row["sub_pct"] = real["step"], real["pct"]
        searches.append(row)
    return {"lots": lots, "searches": searches}
