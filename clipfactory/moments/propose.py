"""Propositions : Opus relit la transcription annotée des signaux ; sa note et celle des signaux sont combinées ; les
candidats forts qu'il n'a pas retenus restent proposés ; pré-cochage des meilleurs (et de tous les clips des spectateurs)."""
import math
import re
from dataclasses import dataclass, field
from string import Template

from clipfactory import scoring
from clipfactory.brain.base import Brain
from clipfactory.brain.prompts import load_prompt
from clipfactory.moments.config import ProposeCfg
from clipfactory.moments.fuse import Candidate
from clipfactory.moments.peaks import COMMUNITY, GAME, VOICE
from clipfactory.pipeline.select import (MAX_OVERLAP, MomentOut, RawSelectOut, SelectOut, chunk_segments,
                                         overlap_ratio, parse_moments)


@dataclass
class Proposal:
    start: float
    end: float
    score: float                     # 0–10
    title: str
    reason: str
    reasons: list[str] = field(default_factory=list)
    prechecked: bool = False
    opus: bool = False
    community: bool = False
    # signaux datés du moment (repères de rythme de l'éditeur) : [instant (s, plage analysée), type, force, détail]
    marks: list[list] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)      # sponsor (écarté), sensitive (jamais pré-coché)
    grid: dict | None = None                             # grille de la note (Moment.criteria)


CLIPS_RE = re.compile(r"^(\d+) clips? de spectateurs \((\d+) vues\)$")
CHAT_RE = re.compile(r"^chat ×(\d+)(, rires)?$")


def summarise(reasons: list[str]) -> list[str]:
    """Une raison par type : clips des spectateurs additionnés, débit du chat maximal, pics de son comptés,
    les autres sans doublon."""
    clips = views = chat = loud = 0
    laughs = False
    others: list[str] = []
    for r in reasons:
        if m := CLIPS_RE.match(r):
            clips, views = clips + int(m.group(1)), views + int(m.group(2))
        elif m := CHAT_RE.match(r):
            chat, laughs = max(chat, int(m.group(1))), laughs or bool(m.group(2))
        elif r.startswith("son +"):
            loud += 1
        elif r not in others:
            others.append(r)
    out = [f"{clips} clip{'s' if clips > 1 else ''} de spectateurs ({views} vues)"] if clips else []
    out += [o for o in others if o.startswith("«")]
    out += [f"chat ×{chat}" + (", rires" if laughs else "")] if chat else []
    out += [o for o in others if not o.startswith("«")]
    out += [f"son fort ×{loud}"] if loud else []
    return out


def hms(t: float) -> str:
    t = int(t)
    return f"{t // 3600}:{t % 3600 // 60:02d}:{t % 60:02d}"


def annotate(segments: list[dict], candidates: list[Candidate], compact: bool = False) -> str:
    """Transcription au format de `select`, avec une ligne « >>> SIGNAL » avant le segment où tombe chaque candidat ;
    `compact` : horodatages à la seconde (le début arrondi en dessous, la fin au-dessus : la phrase reste dedans)."""
    pending = sorted(candidates, key=lambda c: (c.start + c.end) / 2)
    lines = []
    for seg in segments:
        while pending and (pending[0].start + pending[0].end) / 2 < seg["end"]:
            c = pending.pop(0)
            lines.append(f">>> SIGNAL vers {round((c.start + c.end) / 2)} s : {', '.join(c.reasons())}")
        lines.append(f"[{math.floor(seg['start'])}-{math.ceil(seg['end'])}] {seg['text']}" if compact
                     else f"[{seg['start']:.1f}-{seg['end']:.1f}] {seg['text']}")
    return "\n".join(lines)


def max_duration(cfg: ProposeCfg, kind: str | None) -> float:
    """Durée maximale d'un moment : celle de la recherche, ramenée à celle du type de vidéo (gaming : 40 s)."""
    cap = scoring.max_duration(kind)
    return min(cfg.max_duration_s, cap) if cap is not None else cfg.max_duration_s


def ask_opus(segments: list[dict], candidates: list[Candidate], brain: Brain, language: str,
             cfg: ProposeCfg, kind: str | None = None, compact: bool = False) -> tuple[list[MomentOut], int, int]:
    template, _ = load_prompt("propose")
    moments, tin, tout = [], 0, 0
    for chunk in chunk_segments(segments, max_s=cfg.chunk_s):
        if not chunk:                       # 40 min sans parole (pause, musique) : rien à lire
            continue
        lo, hi = chunk[0]["start"], chunk[-1]["end"]
        inside = [c for c in candidates if lo <= (c.start + c.end) / 2 < hi]
        prompt = Template(template).safe_substitute(language=language, min_duration=cfg.min_duration_s,
                                                    max_duration=round(max_duration(cfg, kind)),
                                                    kind_brief=scoring.brief(kind),
                                                    transcript=annotate(chunk, inside, compact))
        res = brain.complete_json(prompt, SelectOut.model_json_schema())
        moments += parse_moments(RawSelectOut.model_validate(res.data).moments)
        tin, tout = tin + (res.input_tokens or 0), tout + (res.output_tokens or 0)
    return moments, tin, tout


def _overlaps(a0: float, a1: float, c: Candidate, margin: float = 15) -> bool:
    return a0 - margin < c.end and c.start < a1 + margin


def _marks(peaks) -> list[list]:
    """[instant, type, force, détail, durée] : la durée couvre une série de kills (doublé, triplé…)."""
    return sorted([round(float(p.t), 2), p.kind, round(float(p.strength), 2), p.detail, round(float(p.span), 1)]
                  for p in peaks)


def _floor(peaks, community: bool = False) -> float | None:
    """Plancher du moment : série de kills du joueur (doublé et plus, toujours pré-cochée), sinon clip demandé
    (« clippez ») ou clippé par des spectateurs ; None sans plancher."""
    series = any(p.kind == GAME and p.strength >= 0.7 for p in peaks)
    return scoring.floor_of(series, community or any(p.kind == VOICE for p in peaks),
                            kill=any(p.kind == GAME for p in peaks))


def _inside(t: float, start: float, end: float) -> bool:
    return start - 2 <= t <= end + 2


KILL_LEAD_S, KILL_TAIL_S = 3.0, 2.0      # le kill se voit : un peu avant lui, un peu après le dernier


def _uncovered_kill(p: "Proposal", kept: list["Proposal"]) -> bool:
    """Kill du joueur qu'aucun moment gardé ne contient : le moment qui le porte est gardé, même s'il chevauche."""
    return any(m[1] == GAME and not any(_inside(m[0], k.start, k.end) for k in kept) for m in p.marks)


def combine(moments: list[MomentOut], candidates: list[Candidate], cfg: ProposeCfg,
            duration_s: float, chat: bool = True, kind: str | None = None) -> list[Proposal]:
    """Propositions notées. Moment noté par la grille : potentiel du type de vidéo (`scoring`), signaux compris
    quand la vidéo a un chat ou des clips de spectateurs (`chat`). Ancienne forme (note globale du cerveau) :
    mélange pondéré de sa note et des signaux, l'IA pesant davantage sans chat."""
    w = cfg.opus_weight if chat else cfg.opus_weight_no_chat
    graded = any(mo.criteria is not None for mo in moments)
    used: set[int] = set()
    out: list[Proposal] = []
    longest = max_duration(cfg, kind) * 1.2
    for mo in moments:
        if not (0 <= mo.start < mo.end <= duration_s) or mo.end - mo.start > longest:
            continue
        if "sponsor" in mo.flags:
            continue
        near = [i for i, c in enumerate(candidates) if _overlaps(mo.start, mo.end, c)]
        # un kill juste avant ou après le moment n'est pas dedans : il ne compte pas pour lui, et son candidat reste
        # proposé à part (sinon ce kill ne serait proposé nulle part)
        used.update(i for i in near if all(_inside(p.t, mo.start, mo.end) for p in candidates[i].peaks if p.kind == GAME))
        signal = float(max((candidates[i].score for i in near), default=0.0))   # numpy → float (résultat en JSON)
        peaks = [p for i in near for p in candidates[i].peaks if p.kind != GAME or _inside(p.t, mo.start, mo.end)]
        # moment de l'IA qui commence juste après son kill (ou finit juste avant) : bornes élargies pour le montrer
        kills = [p for p in peaks if p.kind == GAME]
        start = max(0.0, min(mo.start, min(float(p.t) for p in kills) - KILL_LEAD_S)) if kills else mo.start
        end = min(duration_s, max(mo.end, max(float(p.t + p.span) for p in kills) + KILL_TAIL_S)) if kills else mo.end
        reasons = [p.detail for p in peaks if p.detail]
        community = any(p.kind == COMMUNITY for p in peaks)
        grid = None
        if mo.criteria is not None:
            value, badges = scoring.potential(kind, mo.criteria, duration_s=end - start, signals=signal,
                                              chat=chat, floor=_floor(peaks, community) or False)
            score, grid = value / 10, scoring.grid(kind, mo.criteria, badges)
        else:
            score = 10 * (w * (mo.score or 0.0) / 10 + (1 - w) * signal)
        out.append(Proposal(start, end, score, mo.title_idea, mo.reason, reasons, opus=True,
                            community=community, marks=_marks(peaks), flags=list(mo.flags), grid=grid))
    for i, c in enumerate(candidates):
        # un kill du joueur est toujours proposé, même sans moment d'Opus et sous le seuil des autres signaux
        if i in used or (c.score < cfg.min_signal and not any(p.kind == GAME for p in c.peaks)):
            continue
        mid = (c.start + c.end) / 2
        community = any(p.kind == COMMUNITY for p in c.peaks)
        if graded:
            score = scoring.signal_only(c.score, floor=_floor(c.peaks, community) or False) / 10
        else:
            score = 10 * (1 - cfg.opus_weight) * c.score if moments else 10 * c.score
        out.append(Proposal(c.start, c.end, score, f"Moment à {hms(mid)}", ", ".join(c.reasons()), c.reasons(),
                            community=community, marks=_marks(c.peaks)))
    for p in out:
        p.reasons = summarise(p.reasons)
        if not p.opus:
            p.reason = ", ".join(p.reasons)
    out = [p for p in out if p.score >= cfg.min_score or p.community]
    out.sort(key=lambda p: -p.score)
    kept: list[Proposal] = []                # fenêtres d'Opus qui se recouvrent : un moment proposé une seule fois
    for p in out:
        if all(overlap_ratio(p.start, p.end, k.start, k.end) <= MAX_OVERLAP for k in kept) or _uncovered_kill(p, kept):
            kept.append(p)
    out = kept
    hours = max(duration_s / 3600, 1.0)
    out = out[: max(1, round(cfg.max_per_hour * hours))]
    # pré-cochés : tout ce qui atteint le seuil (l'écran de choix n'en coche jamais plus que le solde ne paie),
    # jamais un sujet sensible ; toujours les clips des spectateurs
    for p in out:
        p.score = float(p.score)
        p.prechecked = bool(p.community or (p.score >= cfg.precheck_min and "sensitive" not in p.flags))
    return out
