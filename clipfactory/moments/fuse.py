"""Regroupe les pics proches en candidats notés : score = Σ poids(type) × intensité max du type, plafonné à 1."""
from dataclasses import dataclass, field

from clipfactory.moments.config import FuseCfg
from clipfactory.moments.peaks import COMMUNITY, Peak


@dataclass
class Candidate:
    start: float
    end: float
    score: float
    peaks: list[Peak] = field(default_factory=list)

    def reasons(self) -> list[str]:
        return [p.detail for p in self.peaks if p.detail]


def fuse(peaks: list[Peak], cfg: FuseCfg, blind: bool = False, duration_s: float | None = None) -> list[Candidate]:
    ps = sorted((p for p in peaks if not (blind and p.kind == COMMUNITY)), key=lambda p: p.t)
    groups: list[list[Peak]] = []
    for p in ps:
        if groups and p.t - groups[-1][-1].t <= cfg.gap_s and p.t - groups[-1][0].t <= cfg.max_span_s:
            groups[-1].append(p)
        else:
            groups.append([p])
    out = []
    for g in groups:
        best: dict[str, float] = {}
        for p in g:
            best[p.kind] = max(best.get(p.kind, 0.0), p.strength)
        score = min(1.0, sum(cfg.weights.get(k, 0.0) * v for k, v in best.items()))
        start = max(0.0, g[0].t - cfg.pad_s)
        last = max(p.t + p.span for p in g)
        end = last + cfg.pad_s if duration_s is None else min(duration_s, last + cfg.pad_s)
        out.append(Candidate(start, end, score, g))
    return sorted(out, key=lambda c: -c.score)
