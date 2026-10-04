"""Étape select : le cerveau propose des moments notés ; on garde ceux qui passent les règles du profil."""
import logging
from dataclasses import dataclass, field
from string import Template
from typing import Any

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from clipfactory.brain.base import Brain
from clipfactory.brain.factory import get_brain
from clipfactory.brain.prompts import load_prompt
from clipfactory.brain.service import ask_validated
from clipfactory.config import ProfileRules, profile_config
from clipfactory.db.models import Clip, ClipState, Moment, Task, Video, VideoState
from clipfactory.pipeline.words import Word
from clipfactory.settings import get_settings
from clipfactory.storage import read_transcript

log = logging.getLogger(__name__)

MAX_OVERLAP = 0.2


class MomentOut(BaseModel):
    start: float
    end: float
    score: float = Field(ge=0, le=10)
    hook: str
    reason: str
    title_idea: str
    flags: list[str] = []


class SelectOut(BaseModel):
    moments: list[MomentOut]


class RawSelectOut(BaseModel):
    """Forme générale seulement : chaque moment est validé à part (un moment faux n'invalide pas les autres)."""
    moments: list[dict[str, Any]]


def parse_moments(raw: list[dict[str, Any]]) -> list[MomentOut]:
    """Note bornée à [0, 10], puis validation moment par moment ; les invalides sont journalisés et ignorés."""
    out = []
    for item in raw:
        score = item.get("score")
        if isinstance(score, int | float) and not isinstance(score, bool):
            item = {**item, "score": min(10.0, max(0.0, float(score)))}
        try:
            out.append(MomentOut.model_validate(item))
        except ValidationError as e:
            log.warning("moment invalide ignoré : %s (%s)", item, e.errors(include_url=False))
    return out


@dataclass
class Candidate:
    start: float
    end: float
    score: float
    hook: str
    reason: str
    title_idea: str
    flags: list[str] = field(default_factory=list)
    rejection: str | None = None


def format_transcript(segments: list[dict]) -> str:
    return "\n".join(f"[{s['start']:.1f}-{s['end']:.1f}] {s['text']}" for s in segments)


def chunk_segments(segments: list[dict], max_s: float = 2400, overlap_s: float = 120) -> list[list[dict]]:
    """Fenêtres de 40 min avec 2 min de recouvrement : un moment à cheval reste trouvable."""
    if not segments:
        return []
    chunks, start, last = [], segments[0]["start"], segments[-1]["start"]
    while True:
        chunks.append([s for s in segments if start <= s["start"] < start + max_s])
        if start + max_s > last:
            return chunks
        start += max_s - overlap_s


def snap_bounds(words: list[Word], start: float, end: float, tol: float = 0.3) -> tuple[int, int] | None:
    """Indices du premier et du dernier mot, si les bornes tombent sur des mots existants."""
    if not words or end <= start:
        return None
    i0 = min(range(len(words)), key=lambda i: abs(words[i]["s"] - start))
    i1 = min(range(len(words)), key=lambda i: abs(words[i]["e"] - end))
    if abs(words[i0]["s"] - start) > tol or abs(words[i1]["e"] - end) > tol or i1 <= i0:
        return None
    return i0, i1


def overlap_ratio(a0: float, a1: float, b0: float, b1: float) -> float:
    inter = max(0.0, min(a1, b1) - max(a0, b0))
    return inter / max(1e-9, min(a1 - a0, b1 - b0))


# Source courte (clip Twitch, extrait déjà choisi) : un clip est attendu, avec ses vraies bornes
SHORT_SOURCE = ("Cette vidéo est déjà un extrait court choisi par l'utilisateur : renvoie au moins son moment "
                "principal, avec son vrai début et sa vraie fin (coupe ce qui traîne avant et après), même si tu le "
                "notes bas.\n")


def retain(cands: list[Candidate], rules: ProfileRules, short_source: bool = False) -> list[Candidate]:
    """Applique durée, note et drapeaux, puis garde tous les meilleurs sans chevauchement. Source courte (un clip
    déjà choisi par l'utilisateur) : le meilleur moment écarté seulement pour sa note est gardé quand même."""
    for c in cands:
        if c.rejection:
            continue
        duration = c.end - c.start
        if not rules.min_duration_s <= duration <= rules.max_duration_s:
            c.rejection = "duration"
        elif c.score < rules.min_score:
            c.rejection = "score"
        elif set(c.flags) & set(rules.excluded_flags):
            c.rejection = "flag"
    selected: list[Candidate] = []
    for c in sorted((c for c in cands if not c.rejection), key=lambda c: -c.score):
        if any(overlap_ratio(c.start, c.end, o.start, o.end) > MAX_OVERLAP for o in selected):
            c.rejection = "overlap"
        else:
            selected.append(c)
    if short_source and not selected:
        low = [c for c in cands if c.rejection == "score"]
        if low:
            best = max(low, key=lambda c: c.score)
            best.rejection = None
            selected.append(best)
    return selected


def cover(selected: list[Candidate], cands: list[Candidate], duration: float, rules: ProfileRules,
          focus: tuple[float, float] | None = None, fallback_title: str = "Clip") -> list[Candidate]:
    """Un seul clip attendu. Source courte (clip Twitch…) : le clip couvre toute la source — l'action muette (kills,
    actions de jeu) est invisible dans la transcription. Passage de l'écran de choix : le clip couvre au moins le
    moment détecté (`focus`, secondes de la source), plus ce qu'Opus ajoute autour, dans la durée maximale."""
    best = max(selected, key=lambda c: c.score) if selected else None
    if best is None:
        best = Candidate(0.0, duration, 5.0, "", "moment choisi", fallback_title)
        cands.append(best)
    for c in selected:
        if c is not best:
            c.rejection = "overlap"
    if focus is None:
        best.start, best.end = 0.0, duration
    else:
        a, b = focus
        start, end = min(best.start, a), max(best.end, b)
        if end - start > rules.max_duration_s:
            start, end = a, min(b, a + rules.max_duration_s)
        best.start, best.end = max(0.0, start), min(duration, end)
    best.rejection = None
    return [best]


def select_moments(s: Session, task: Task, brain: Brain | None = None) -> None:
    settings = get_settings()
    video = s.get(Video, task.video_id)
    transcript = read_transcript(video.id)
    words: list[Word] = transcript["words"]
    rules = profile_config(s, video.profile_id).rules
    short_source = video.duration_s is not None and video.duration_s <= rules.max_duration_s
    template, version = load_prompt("select")
    cands: list[Candidate] = []
    for chunk in chunk_segments(transcript["segments"]):
        brain = brain or get_brain(settings)
        brief = (f"Consignes de ce compte, prioritaires sur les critères ci-dessus :\n{rules.brief.strip()}\n"
                 if rules.brief.strip() else "") + (SHORT_SOURCE if short_source else "")
        prompt = Template(template).safe_substitute(
            language=transcript["language"], min_duration=int(rules.min_duration_s),
            max_duration=int(rules.max_duration_s), brief=brief,
            transcript=format_transcript(chunk))
        out = ask_validated(s, task, brain, stage="select", prompt=prompt, prompt_version=version,
                            model=RawSelectOut, limit_per_hour=settings.brain_max_calls_per_hour,
                            schema=SelectOut.model_json_schema())
        for m in parse_moments(out.moments):
            c = Candidate(m.start, m.end, m.score, m.hook, m.reason, m.title_idea, m.flags)
            if (snapped := snap_bounds(words, m.start, m.end)) is None:
                c.rejection = "bounds_not_on_words"
            else:
                c.start, c.end = words[snapped[0]]["s"], words[snapped[1]]["e"]
            cands.append(c)
    selected = retain(cands, rules, short_source)
    if video.passage and video.focus_start_s is not None:
        base = video.range_start_s or 0.0
        selected = cover(selected, cands, video.duration_s, rules,
                         focus=(video.focus_start_s - base, video.focus_end_s - base), fallback_title=video.title or "Clip")
    elif short_source:
        selected = cover(selected, cands, video.duration_s, rules, fallback_title=video.title or "Clip")
    for c in cands:
        row = Moment(video_id=video.id, start_s=c.start, end_s=c.end, score=c.score, hook=c.hook,
                     reason=c.reason, title_idea=c.title_idea, flags=c.flags, selected=c in selected,
                     rejection_reason=c.rejection, prompt_version=version)
        s.add(row)
        if c in selected:
            s.add(Clip(video_id=video.id, moment=row, start_s=c.start, end_s=c.end, state=ClipState.ANALYZING))
    if not selected:
        video.state = VideoState.NO_CLIPS
    s.flush()
