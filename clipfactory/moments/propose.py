"""Propositions : Opus relit la transcription annotée des signaux ; sa note et celle des signaux sont combinées ; les
candidats forts qu'il n'a pas retenus restent proposés ; pré-cochage des meilleurs (et de tous les clips des spectateurs)."""
import re
from dataclasses import dataclass, field
from string import Template

from clipfactory.brain.base import Brain
from clipfactory.brain.prompts import load_prompt
from clipfactory.moments.config import ProposeCfg
from clipfactory.moments.fuse import Candidate
from clipfactory.moments.peaks import COMMUNITY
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


def annotate(segments: list[dict], candidates: list[Candidate]) -> str:
    """Transcription au format de `select`, avec une ligne « >>> SIGNAL » avant le segment où tombe chaque candidat."""
    pending = sorted(candidates, key=lambda c: (c.start + c.end) / 2)
    lines = []
    for seg in segments:
        while pending and (pending[0].start + pending[0].end) / 2 < seg["end"]:
            c = pending.pop(0)
            lines.append(f">>> SIGNAL vers {round((c.start + c.end) / 2)} s : {', '.join(c.reasons())}")
        lines.append(f"[{seg['start']:.1f}-{seg['end']:.1f}] {seg['text']}")
    return "\n".join(lines)


def ask_opus(segments: list[dict], candidates: list[Candidate], brain: Brain, language: str,
             cfg: ProposeCfg) -> tuple[list[MomentOut], int, int]:
    template, _ = load_prompt("propose")
    moments, tin, tout = [], 0, 0
    for chunk in chunk_segments(segments):
        if not chunk:                       # 40 min sans parole (pause, musique) : rien à lire
            continue
        lo, hi = chunk[0]["start"], chunk[-1]["end"]
        inside = [c for c in candidates if lo <= (c.start + c.end) / 2 < hi]
        prompt = Template(template).safe_substitute(language=language, min_duration=cfg.min_duration_s,
                                                    max_duration=cfg.max_duration_s,
                                                    transcript=annotate(chunk, inside))
        res = brain.complete_json(prompt, SelectOut.model_json_schema())
        moments += parse_moments(RawSelectOut.model_validate(res.data).moments)
        tin, tout = tin + (res.input_tokens or 0), tout + (res.output_tokens or 0)
    return moments, tin, tout


def _overlaps(a0: float, a1: float, c: Candidate, margin: float = 15) -> bool:
    return a0 - margin < c.end and c.start < a1 + margin


def _marks(peaks) -> list[list]:
    return sorted([round(p.t, 2), p.kind, round(float(p.strength), 2), p.detail] for p in peaks)


def combine(moments: list[MomentOut], candidates: list[Candidate], cfg: ProposeCfg,
            duration_s: float, chat: bool = True) -> list[Proposal]:
    """`chat` : la vidéo a un chat ou des clips de spectateurs ; sinon la note d'Opus pèse davantage."""
    w = cfg.opus_weight if chat else cfg.opus_weight_no_chat
    used: set[int] = set()
    out: list[Proposal] = []
    for mo in moments:
        if not (0 <= mo.start < mo.end <= duration_s) or mo.end - mo.start > cfg.max_duration_s * 1.2:
            continue
        near = [i for i, c in enumerate(candidates) if _overlaps(mo.start, mo.end, c)]
        used.update(near)
        signal = max((candidates[i].score for i in near), default=0.0)
        reasons = [r for i in near for r in candidates[i].reasons()]
        out.append(Proposal(mo.start, mo.end, 10 * (w * mo.score / 10 + (1 - w) * signal), mo.title_idea, mo.reason,
                            reasons, opus=True,
                            community=any(p.kind == COMMUNITY for i in near for p in candidates[i].peaks),
                            marks=_marks(p for i in near for p in candidates[i].peaks)))
    for i, c in enumerate(candidates):
        if i in used or c.score < cfg.min_signal:
            continue
        mid = (c.start + c.end) / 2
        out.append(Proposal(c.start, c.end, 10 * (1 - cfg.opus_weight) * c.score if moments else 10 * c.score,
                            f"Moment à {hms(mid)}", ", ".join(c.reasons()), c.reasons(),
                            community=any(p.kind == COMMUNITY for p in c.peaks), marks=_marks(c.peaks)))
    for p in out:
        p.reasons = summarise(p.reasons)
        if not p.opus:
            p.reason = ", ".join(p.reasons)
    out = [p for p in out if p.score >= cfg.min_score or p.community]
    out.sort(key=lambda p: -p.score)
    kept: list[Proposal] = []                # fenêtres d'Opus qui se recouvrent : un moment proposé une seule fois
    for p in out:
        if all(overlap_ratio(p.start, p.end, k.start, k.end) <= MAX_OVERLAP for k in kept):
            kept.append(p)
    out = kept
    hours = max(duration_s / 3600, 1.0)
    out = out[: max(1, round(cfg.max_per_hour * hours))]
    budget = max(1, round(cfg.precheck_per_hour * hours))
    for p in out:
        if p.community or (budget > 0 and p.score >= cfg.precheck_min):
            p.prechecked = True
            budget -= 0 if p.community else 1
    return out
