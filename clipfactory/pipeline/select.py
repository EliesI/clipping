"""Étape select : le cerveau propose des moments notés ; on garde ceux qui passent les règles du profil."""
import logging
from dataclasses import dataclass, field
from string import Template
from typing import Any

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from clipfactory import credits, scoring
from clipfactory.brain.base import Brain
from clipfactory.brain.factory import get_brain
from clipfactory.brain.prompts import load_prompt
from clipfactory.brain.service import ask_validated
from clipfactory.config import ProfileRules, profile_config
from clipfactory.db.models import Clip, ClipState, Moment, Task, Video, VideoState
from clipfactory.pipeline.words import Word
from clipfactory.scoring import Criteria, grid, potential
from clipfactory.settings import get_settings
from clipfactory.storage import read_transcript

log = logging.getLogger(__name__)

MAX_OVERLAP = 0.2


class MomentOut(BaseModel):
    start: float
    end: float
    score: float | None = Field(None, ge=0, le=10)    # ancienne forme (note globale) ; sinon calculée de la grille
    criteria: Criteria | None = None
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
    criteria: Criteria | None = None         # grille du cerveau (note recalculée si les bornes changent)
    grid: dict | None = None                 # contenu de Moment.criteria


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


SENTENCE_END = (".", "!", "?", "…")
PAUSE_S = 1.5          # un silence plus long que ça sépare aussi deux phrases (sinon : la ponctuation)
# un moment proposé dans un passage qui reprend plus de 30 % du moment détecté d'un passage voisin raconte l'histoire
# du voisin : écarté, sinon deux clips de la même vidéo racontent la même chose
SIBLING_SHARE = 0.3
# en passage, un moment proposé doit couvrir au moins 30 % du moment détecté (ou être couvert à 30 % par lui)
FOCUS_SHARE = 0.3
# en passage, un moment noté sous ce plancher par le cerveau (il le juge raté) laisse la place au moment détecté
PASSAGE_FLOOR = 4.0


def _ends_sentence(words: list[Word], i: int) -> bool:
    if words[i]["w"].strip().endswith(SENTENCE_END):
        return True
    return i + 1 >= len(words) or words[i + 1]["s"] - words[i]["e"] >= PAUSE_S


def sentence_bounds(words: list[Word], start: float, end: float, back_s: float = 6.0,
                    forward_s: float = 8.0) -> tuple[float, float]:
    """Bornes calées sur des phrases entières : un début en pleine phrase recule au début de la phrase (sinon avance
    à la suivante), une fin en pleine phrase avance jusqu'à la fin de la phrase (sinon recule à la précédente). Une
    borne posée dans un silence (action muette d'un jeu, réaction) ne bouge pas."""
    if not words or end <= start:
        return start, end
    k = next((i for i, w in enumerate(words) if w["e"] > start), None)
    if k is not None and words[k]["s"] <= start + 1.0 and not (k == 0 or _ends_sentence(words, k - 1)):
        back = next((i for i in range(k - 1, -1, -1)
                     if (i == 0 or _ends_sentence(words, i - 1)) and words[k]["s"] - words[i]["s"] <= back_s), None)
        fwd = next((i for i in range(k + 1, len(words))
                    if _ends_sentence(words, i - 1) and words[i]["s"] - start <= 4.0), None)
        if back is not None:
            start = words[back]["s"]
        elif fwd is not None and words[fwd]["s"] < end:
            start = words[fwd]["s"]
    k = next((i for i in range(len(words) - 1, -1, -1) if words[i]["s"] < end), None)
    if k is not None and words[k]["e"] >= end - 1.0 and not _ends_sentence(words, k):
        fwd = next((i for i in range(k, len(words)) if _ends_sentence(words, i) and words[i]["e"] - end <= forward_s),
                   None)
        back = next((i for i in range(k - 1, -1, -1)
                     if _ends_sentence(words, i) and end - words[i]["e"] <= back_s and words[i]["e"] > start), None)
        if fwd is not None:
            end = words[fwd]["e"]
        elif back is not None:
            end = words[back]["e"]
    elif k is not None and words[k]["e"] > end:
        end = words[k]["e"]
    return start, end


def fit_duration(words: list[Word], start: float, end: float, duration: float,
                 rules: ProfileRules) -> tuple[float, float]:
    """Durée ramenée entre le minimum et le maximum du profil, phrase par phrase quand c'est possible : un clip trop
    court s'allonge des phrases suivantes (puis précédentes), un clip trop long s'arrête à la dernière phrase finie."""
    ends = [w["e"] for i, w in enumerate(words) if _ends_sentence(words, i)]
    starts = [w["s"] for i, w in enumerate(words) if i == 0 or _ends_sentence(words, i - 1)]
    if end - start < rules.min_duration_s:
        end = next((e for e in ends if e - start >= rules.min_duration_s and e <= duration), end)
        if end - start < rules.min_duration_s:
            end = min(duration, start + rules.min_duration_s)
        if end - start < rules.min_duration_s:
            start = next((s for s in reversed(starts) if end - s >= rules.min_duration_s), max(0.0, end - rules.min_duration_s))
    if end - start > rules.max_duration_s:
        end = next((e for e in reversed(ends) if start + rules.min_duration_s <= e <= start + rules.max_duration_s),
                   start + rules.max_duration_s)
    return max(0.0, start), min(duration, end)


def _share(c: Candidate, a: float, b: float) -> float:
    """Part du moment [a, b] reprise par le candidat."""
    return max(0.0, min(c.end, b) - max(c.start, a)) / max(1e-9, b - a)


def cover(selected: list[Candidate], cands: list[Candidate], duration: float, rules: ProfileRules,
          focus: tuple[float, float] | None = None, fallback_title: str = "Clip", words: list[Word] | None = None,
          siblings: list[tuple[float, float]] = (), fallback: tuple[float, dict | None] = (5.0, None),
          keep: tuple[float, float] | None = None) -> list[Candidate]:
    """Un seul clip attendu. Source courte (clip Twitch…) : le clip couvre toute la source — l'action muette (kills,
    actions de jeu) est invisible dans la transcription. Passage de l'écran de choix (`focus`, secondes de la
    source) : l'utilisateur a déjà choisi ce moment, la note minimale du profil ne s'applique donc pas ; le meilleur
    moment proposé sur le moment détecté est gardé, sauf s'il raconte celui d'un passage voisin (`siblings`). Le
    clip couvre au moins le moment détecté, calé sur des phrases entières, dans les durées du profil. `fallback` :
    note et grille du moment proposé à l'écran de choix, reprises quand aucun moment du cerveau ne convient. `keep` :
    plage que le clip couvre toujours (série de kills lue à l'écran, souvent jouée sans un mot)."""
    if focus is None:
        best = max(selected, key=lambda c: c.score) if selected else None
        if best is None:
            best = Candidate(0.0, duration, 5.0, "", "moment choisi", fallback_title)
            cands.append(best)
        for c in selected:
            if c is not best:
                c.rejection = "overlap"
        best.start, best.end = 0.0, duration
        best.rejection = None
        return [best]
    a, b = focus
    if keep is not None:
        a, b = min(a, keep[0]), max(b, keep[1])
    eligible = []
    for c in cands:
        if c.rejection not in (None, "score", "overlap", "duration") or c.score < PASSAGE_FLOOR:   # durée : recalée
            continue
        if overlap_ratio(c.start, c.end, a, b) < FOCUS_SHARE:
            if c.rejection is None:
                c.rejection = "off_focus"
        elif any(_share(c, sa, sb) > SIBLING_SHARE for sa, sb in siblings):
            c.rejection = "sibling"
        else:
            eligible.append(c)
    best = max(eligible, key=lambda c: c.score) if eligible else None
    for c in eligible:
        if c is not best:
            c.rejection = "overlap"
    if best is None:
        best = Candidate(a, b, fallback[0], "", "moment choisi", fallback_title, grid=fallback[1])
        cands.append(best)
    start, end = min(best.start, a), max(best.end, b)
    if end - start > rules.max_duration_s:
        start, end = (best.start, best.end) if best.end - best.start <= rules.max_duration_s else (a, b)
    if words:
        start, end = sentence_bounds(words, max(0.0, start), min(duration, end))
        start, end = fit_duration(words, start, end, duration, rules)
    if keep is not None:                       # les kills d'abord : la parole autour ne doit pas les couper
        start, end = min(start, keep[0]), max(end, keep[1])
        if end - start > rules.max_duration_s:
            start = max(start, keep[1] - rules.max_duration_s)
            end = min(end, start + rules.max_duration_s)
    best.start, best.end = max(0.0, start), min(duration, end)
    best.rejection = None
    return [best]


def kind_brief(kind: str | None) -> str:
    return f"Type de vidéo, à garder en tête pour noter :\n{scoring.brief(kind)}\n"


def rescore(c: Candidate, kind: str | None, signals: list[dict] = ()) -> None:
    """Note (0–10) d'un candidat noté par la grille : potentiel du type de vidéo, à la durée actuelle, avec les signaux
    du moment proposé qui tombent dans ses bornes (chat, kills…), comme à la recherche des moments."""
    if c.criteria is None:
        return
    inside = [x for x in signals if c.start - 2 <= x["t"] <= c.end]
    rich = any(x.get("kind") in ("chat", "community_clip", "game") for x in signals)
    series = any(x.get("kind") == "game" and x.get("strength", 0) >= SERIES_STRENGTH for x in inside)
    floor = scoring.floor_of(series, any(x.get("kind") == "voice" for x in inside),
                             kill=any(x.get("kind") == "game" for x in inside))
    value, badges = potential(kind, c.criteria, duration_s=c.end - c.start,
                              signals=max((x.get("strength", 0) for x in inside), default=0.0), chat=rich,
                              floor=floor or False)
    c.score, c.grid = round(value / 10, 2), grid(kind, c.criteria, badges)


def proposal_of(s: Session, video: Video) -> Moment | None:
    """Moment de l'écran de choix d'où vient ce passage (None : passage ajouté à la main)."""
    if video.parent_id is None or video.focus_start_s is None:
        return None
    return s.scalar(select(Moment).where(Moment.video_id == video.parent_id, Moment.proposal.is_(True),
                                         func.abs(Moment.start_s - video.focus_start_s) < 0.5,
                                         func.abs(Moment.end_s - video.focus_end_s) < 0.5))


def proposal_title(m: Moment | None) -> str:
    """Titre du bandeau quand aucun moment du cerveau ne convient : l'idée de titre du moment proposé, sinon son
    accroche, sinon rien (pas de bandeau). Jamais le titre de la vidéo : celui du live, le même pour tous ses clips."""
    if m is None:
        return ""
    title = (m.title_idea or "").strip()
    if title and not title.startswith("Moment à "):     # moment des seuls signaux : titre sans contenu
        return title
    return (m.hook or "").strip()


def capped_rules(rules: ProfileRules, kind: str | None) -> ProfileRules:
    """Règles du profil, durée maximale ramenée à celle du type de vidéo (clip gaming : 40 s au plus)."""
    cap = scoring.max_duration(kind)
    if cap is None or cap >= rules.max_duration_s:
        return rules
    return rules.model_copy(update={"max_duration_s": cap, "min_duration_s": min(rules.min_duration_s, cap)})


def proposal_note(s: Session, video: Video) -> tuple[float, dict | None]:
    """Note et grille du moment proposé d'où vient ce passage (5,0 sans grille s'il est introuvable)."""
    m = proposal_of(s, video)
    return (m.score, m.criteria) if m is not None else (5.0, None)


SERIES_STRENGTH = 0.7         # pic de jeu à partir duquel c'est une série (doublé et plus), pas un kill seul
KILL_BEFORE_S = 4.0           # le fil affiche un kill 1 à 2 s après qu'il a eu lieu : marge avant la série
KILL_AFTER_S = 3.0
SERIES_SPAN_S = 10.0          # durée d'une série quand la recherche ne l'a pas notée (propositions plus anciennes)


def passage_signals(m: Moment | None, base: float) -> list[dict]:
    """Signaux datés du moment proposé, en secondes du passage."""
    return [{**x, "t": x["t"] - base} for x in ((m.sources or []) if m is not None else []) if "t" in x]


def kill_window(signals: list[dict]) -> tuple[float, float] | None:
    """Plage que le clip doit couvrir : chaque série de kills du joueur, avec ses marges."""
    series = [x for x in signals if x.get("kind") == "game" and x.get("strength", 0) >= SERIES_STRENGTH]
    if not series:
        return None
    return (min(x["t"] for x in series) - KILL_BEFORE_S,
            max(x["t"] + (x.get("span") or SERIES_SPAN_S) for x in series) + KILL_AFTER_S)


def select_moments(s: Session, task: Task, brain: Brain | None = None) -> None:
    settings = get_settings()
    video = s.get(Video, task.video_id)
    transcript = read_transcript(video.id)
    words: list[Word] = transcript["words"]
    rules = capped_rules(profile_config(s, video.profile_id).rules, video.kind)
    short_source = video.duration_s is not None and video.duration_s <= rules.max_duration_s
    template, version = load_prompt("select")
    kind = video.kind
    # vidéo de l'agent : langue du streamer, pas celle devinée par la transcription (voix du jeu dans une autre langue)
    language = video.language if video.agent_run_id and video.language else transcript["language"]
    cands: list[Candidate] = []
    for chunk in chunk_segments(transcript["segments"]):
        brain = brain or get_brain(settings, "select")
        brief = (f"Consignes de ce compte, prioritaires sur les critères ci-dessus :\n{rules.brief.strip()}\n"
                 if rules.brief.strip() else "") + (SHORT_SOURCE if short_source else "")
        prompt = Template(template).safe_substitute(
            language=language, min_duration=int(rules.min_duration_s),
            max_duration=int(rules.max_duration_s), brief=brief, kind_brief=kind_brief(kind),
            transcript=format_transcript(chunk))
        out = ask_validated(s, task, brain, stage="select", prompt=prompt, prompt_version=version,
                            model=RawSelectOut, limit_per_hour=settings.brain_max_calls_per_hour,
                            schema=SelectOut.model_json_schema())
        for m in parse_moments(out.moments):
            c = Candidate(m.start, m.end, m.score or 0.0, m.hook, m.reason, m.title_idea, m.flags, criteria=m.criteria)
            if (snapped := snap_bounds(words, m.start, m.end)) is None:
                c.rejection = "bounds_not_on_words"
            else:
                c.start, c.end = words[snapped[0]]["s"], words[snapped[1]]["e"]
            rescore(c, kind)
            cands.append(c)
    selected = retain(cands, rules, short_source)
    # vidéo montée directement : au plus un clip par clip réservé (les meilleurs), les autres réservés sont rendus
    direct = not video.passage and video.owner_id is not None and video.credits_reserved > 0
    if direct and len(selected) > video.credits_reserved:
        selected = sorted(selected, key=lambda c: -c.score)[:video.credits_reserved]
    if video.passage and video.focus_start_s is not None:
        base = video.range_start_s or 0.0
        siblings = [] if video.parent_id is None else [
            (v.focus_start_s - base, v.focus_end_s - base) for v in s.scalars(
                select(Video).where(Video.parent_id == video.parent_id, Video.id != video.id,
                                    Video.focus_start_s.is_not(None), Video.focus_end_s.is_not(None)))]
        proposal = proposal_of(s, video)
        signals = passage_signals(proposal, base)
        selected = cover(selected, cands, video.duration_s, rules,
                         focus=(video.focus_start_s - base, video.focus_end_s - base), fallback_title=proposal_title(proposal),
                         words=words, siblings=siblings,
                         fallback=(proposal.score, proposal.criteria) if proposal is not None else (5.0, None),
                         keep=kill_window(signals))
    elif short_source:
        signals = []
        selected = cover(selected, cands, video.duration_s, rules, fallback_title=video.title or "Clip")
    else:
        signals = []
    for c in selected:                         # bornes recalées : la note suit la durée finale (et les signaux)
        rescore(c, kind, signals)
    for c in cands:
        row = Moment(video_id=video.id, start_s=c.start, end_s=c.end, score=c.score, hook=c.hook,
                     reason=c.reason, title_idea=c.title_idea, flags=c.flags, selected=c in selected,
                     rejection_reason=c.rejection, prompt_version=version, criteria=c.grid)
        s.add(row)
        if c in selected:
            s.add(Clip(video_id=video.id, moment=row, start_s=c.start, end_s=c.end, state=ClipState.ANALYZING))
    if not selected:
        video.state = VideoState.NO_CLIPS
    if direct:
        credits.release_unused(s, video, len(selected), "clips non obtenus rendus")
    s.flush()
