"""Version effective d'un clip : l'automatique, plus les retouches du montage (spec éditeur §6)."""
from clipfactory.config import TemplateConfig
from clipfactory.montage.model import FramingSegment, Montage, deep_merge
from clipfactory.pipeline.analyze.plan import ClipPlan, ShotPlan
from clipfactory.pipeline.words import Word, words_between


def plan_range(clip_start: float, clip_end: float, montage: Montage | None) -> tuple[float, float]:
    """Plage à analyser : celle du clip, élargie aux bornes du montage."""
    if montage is None:
        return clip_start, clip_end
    return min(clip_start, montage.trim.start), max(clip_end, montage.trim.end)


def covers(plan: ClipPlan, start: float, end: float) -> bool:
    return plan.start <= start + 1e-3 and plan.end >= end - 1e-3


def follow_targets(montage: Montage | None) -> list[list[float]]:
    """Suivis demandés par le montage : [début, fin, instant, x, y], triés (comparés à `plan.follows`)."""
    if montage is None:
        return []
    return sorted([s.start, s.end, *s.follow] for s in montage.framing if s.follow)


def plan_fits(plan: ClipPlan, montage: Montage | None, start: float, end: float) -> bool:
    """Le plan sert ce montage : il couvre ses bornes et a calculé exactement ses suivis."""
    return covers(plan, start, end) and sorted(plan.follows) == follow_targets(montage)


def slice_plan(plan: ClipPlan, start: float, end: float) -> ClipPlan:
    """Sous-plan couvrant [start, end] (images réindexées à partir de 0)."""
    a0 = max(0, min(plan.frames, round((start - plan.start) * plan.fps)))
    a1 = max(a0, min(plan.frames, round((end - plan.start) * plan.fps)))
    shots = []
    for sh in plan.shots:
        lo, hi = max(sh.a, a0), min(sh.b, a1)
        if hi <= lo:
            continue
        i, j = lo - sh.a, hi - sh.a
        shots.append(ShotPlan(
            a=lo - a0, b=hi - a0, layout=sh.layout[i:j], x=sh.x[i:j], zoom=sh.zoom[i:j],
            sx=[v[i:j] for v in sh.sx] if sh.sx else None, sy=[v[i:j] for v in sh.sy] if sh.sy else None,
            size=sh.size, box=sh.box, fallback=sh.fallback,
            tops=[v[i:j] for v in sh.tops] if sh.tops else None, gx=sh.gx[i:j] if sh.gx else None,
            y=sh.y[i:j] if sh.y else None, panels=sh.panels[i:j] if sh.panels else None,
            fx=sh.fx[i:j] if sh.fx else None, zones=sh.zones[i:j] if sh.zones else None,
            bg=sh.bg[i:j] if sh.bg else None))
    return plan.model_copy(update={"start": plan.start + a0 / plan.fps, "end": plan.start + a1 / plan.fps,
                                   "frames": a1 - a0, "shots": shots})


def apply_framing(plan: ClipPlan, segments: list[FramingSegment]) -> ClipPlan:
    """Chaque image dont l'instant tombe dans un segment prend son cadrage (champs absents : automatique).
    `x` règle aussi le centre du jeu de la mise en page camsplit ; l'écran partagé n'est possible qu'à deux
    personnes suivies, ou avec des cadres choisis à la main."""
    if not segments:
        return plan
    out = plan.model_copy(deep=True)
    for sh in out.shots:
        n = sh.b - sh.a
        for k in range(n):
            t = out.start + (sh.a + k) / out.fps
            seg = next((s for s in segments if s.start - 1e-6 <= t < s.end - 1e-6), None)
            if seg is None:
                continue
            if seg.layout is not None and (seg.layout != "STACK" or sh.sx or seg.panels):
                sh.layout[k] = seg.layout
            if seg.follow and sh.fx and sh.fx[k] is not None and seg.x is None:
                sh.x[k] = sh.fx[k]                 # personne suivie : cadre unique centré sur elle
                if seg.layout is None:
                    sh.layout[k] = "S0"
            if seg.x is not None:
                sh.x[k] = seg.x
                if sh.gx is None:
                    sh.gx = [0.5] * n
                sh.gx[k] = seg.x
            if seg.zoom is not None:
                sh.zoom[k] = seg.zoom
            if seg.y is not None:
                if sh.y is None:
                    sh.y = [None] * n
                sh.y[k] = seg.y
            if seg.panels:
                if sh.panels is None:
                    sh.panels = [None] * n
                sh.panels[k] = seg.panels
            if seg.zones is not None:
                if sh.zones is None:
                    sh.zones, sh.bg = [None] * n, [None] * n
                sh.zones[k] = [z.model_dump() for z in seg.zones]
                sh.bg[k] = seg.background
    return out


def stack_spans(plan: ClipPlan) -> list[tuple[float, float]]:
    """Intervalles (temps source) où l'écran partagé est possible : plans à deux personnes."""
    return [(round(plan.start + s.a / plan.fps, 3), round(plan.start + s.b / plan.fps, 3)) for s in plan.shots if s.sx]


def effective_words(all_words: list[Word], montage: Montage | None, start: float, end: float) -> list[Word]:
    """Mots du clip après retouches ; chacun garde en `i` son indice dans la transcription (clé du montage)."""
    words = [{**w, "i": i} for i, w in enumerate(all_words)]
    if montage is not None:
        edited = []
        for i, w in enumerate(words):
            e = montage.words.get(i)
            if e is None:
                edited.append(w)
                continue
            if e.hidden:
                continue
            item = {**w, "w": f" {e.text.strip()}" if e.text else w["w"],
                    "s": e.start if e.start is not None else w["s"],
                    "e": e.end if e.end is not None else w["e"]}
            if e.group is not None:
                item["g"] = e.group
            edited.append(item)
        words = sorted(edited, key=lambda w: w["s"])
    return words_between(words, start, end)


def effective_template(base: dict, montage: Montage | None) -> TemplateConfig:
    return TemplateConfig.model_validate(deep_merge(base, montage.style.overrides) if montage else base)


def effective_title(auto_title: str, montage: Montage | None) -> str | None:
    if montage is None:
        return auto_title
    if montage.title.enabled is False:
        return None
    return montage.title.text if montage.title.text is not None else auto_title


def effective_keyword(auto_keyword: str | None, montage: Montage | None) -> str | None:
    return montage.hook_keyword if montage is not None and montage.hook_keyword else auto_keyword
