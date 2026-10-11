"""Entrées du rendu d'un clip, montage compris : partagées par le worker et l'aperçu de l'éditeur, pour que
l'aperçu affiche exactement l'ASS du rendu final.

`prepare_from` n'utilise pas la base : il tourne aussi sur les workers GPU distants, à partir d'un `PrepareContext`
construit par le serveur."""
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.config import TemplateConfig, load_framing
from clipfactory.db.models import Clip, Template
from clipfactory.errors import PermanentError
from clipfactory.montage.apply import (
    apply_framing, covers, effective_keyword, effective_template, effective_title, effective_words, plan_fits,
    slice_plan,
)
from clipfactory.montage.cuts import Frames, cut_plan, remap_span, remap_words, removed_frames
from clipfactory.montage.model import Montage
from clipfactory.pipeline.analyze.plan import ClipPlan
from clipfactory.pipeline.render.band import title_band
from clipfactory.pipeline.render.frame import CamLayout, GameLayout
from clipfactory.pipeline.render.subtitles import HookTiming, build_ass, plan_hook
from clipfactory.pipeline.words import Word
from clipfactory.settings import get_settings
from clipfactory.storage import read_plan_key, read_transcript


class NeedsAnalysis(Exception):
    """Les bornes du montage sortent de la plage analysée : relancer analyze avant le rendu."""


@dataclass
class RenderInputs:
    plan: ClipPlan
    words: list[Word]
    tpl: TemplateConfig
    template_name: str
    title: str | None
    keyword: str | None
    band: int
    first_cut: float | None
    ass: str
    hook: HookTiming | None
    montage: Montage | None
    face_frac: float
    cam: CamLayout | None = None       # mise en page camsplit (modèle camsplit et webcam connue), sinon None
    game: GameLayout | None = None     # réglages du cadrage GAME (jeu sur fond flou)
    # passages coupés : images [a, b) de la source à sauter (relatives à plan.start) et nombre d'images source ;
    # `plan` ne contient que les images gardées, sous-titres et bandes sont recalés sur le clip coupé
    skip: Frames | None = None
    src_frames: int = 0
    # contours des éléments de l'ASS en pixels de sortie (titre, sous-titres, bandes), pour l'éditeur
    boxes: dict | None = None

    def out_span(self, s: float, e: float) -> tuple[float, float] | None:
        """Intervalle source → secondes depuis le début du clip coupé ; None s'il est entièrement coupé."""
        span = remap_span(s, e, self.plan.start, self.plan.fps, self.skip or [])
        return None if span is None else (span[0] - self.plan.start, span[1] - self.plan.start)


class PrepareContext(BaseModel):
    """Tout ce que la base apporte au rendu d'un clip ; le plan et la transcription sont relus dans le stockage."""
    video_id: int
    clip_id: int
    start_s: float
    end_s: float
    plan_path: str | None
    template_name: str                  # modèle effectif : celui du montage, sinon celui demandé, sinon le profil
    template_config: dict[str, Any]
    title_idea: str | None
    hook_keyword: str | None
    cam_box: list[int] | None
    montage: dict[str, Any] | None
    stack_face_frac: float


def context_for(s: Session, clip: Clip, template_name: str | None, montage: Montage | None) -> PrepareContext:
    name = montage.style.template if montage else (template_name or clip.video.profile.template.name)
    row = s.scalar(select(Template).where(Template.name == name))
    if row is None:
        raise PermanentError(f"modèle de style inconnu : {name}")
    return PrepareContext(
        video_id=clip.video_id, clip_id=clip.id, start_s=clip.start_s, end_s=clip.end_s, plan_path=clip.plan_path,
        template_name=name, template_config=row.config, title_idea=clip.moment.title_idea,
        hook_keyword=clip.hook_keyword, cam_box=clip.video.cam_box,
        montage=montage.model_dump(mode="json") if montage else None,
        stack_face_frac=load_framing(get_settings().config_dir).stack_face_frac)


def game_everywhere(plan: ClipPlan, segments) -> ClipPlan:
    """Toutes les images en GAME centré, sauf celles couvertes par un segment de cadrage du montage."""
    out = plan.model_copy(deep=True)
    for sh in out.shots:
        for k in range(sh.b - sh.a):
            t = out.start + (sh.a + k) / out.fps
            if any(s.layout is not None and s.start - 1e-6 <= t < s.end - 1e-6 for s in segments):
                continue
            sh.layout[k], sh.x[k] = "GAME", 0.5
    return out


def prepare_from(ctx: PrepareContext) -> RenderInputs:
    plan = read_plan_key(ctx.plan_path)
    if plan is None:
        raise NeedsAnalysis("clip pas encore analysé")
    montage = Montage.model_validate(ctx.montage) if ctx.montage is not None else None
    if montage is not None:
        if not plan_fits(plan, montage, montage.trim.start, montage.trim.end):
            raise NeedsAnalysis("bornes ou suivis du montage pas encore analysés")
        plan = apply_framing(slice_plan(plan, montage.trim.start, montage.trim.end), montage.framing)
    elif plan.start < ctx.start_s - 1 / plan.fps or plan.end > ctx.end_s + 1 / plan.fps:
        # plan élargi par une analyse enchaînée puis montage effacé : l'automatique reste aux bornes du clip
        plan = slice_plan(plan, max(plan.start, ctx.start_s), min(plan.end, ctx.end_s))
    tpl = effective_template(ctx.template_config, montage)
    all_words = read_transcript(ctx.video_id)["words"]
    words = effective_words(all_words, montage, plan.start, plan.end)
    title = effective_title(ctx.title_idea, montage)
    keyword = effective_keyword(ctx.hook_keyword, montage)
    face_frac = ctx.stack_face_frac
    cam = None
    # zone de webcam : celle choisie dans le montage, sinon celle de la vidéo ([] : pas de webcam)
    cam_box = montage.cam_box if montage is not None and montage.cam_box is not None else ctx.cam_box
    if tpl.layout == "camsplit" and cam_box:
        cs = tpl.camsplit
        cam = CamLayout(tuple(cam_box), cs.cam_h, cs.sharpen)
        # titre posé en haut de la zone jeu, par-dessus l'image (jamais de bandeau réservé), sauf hauteur choisie
        # à la main dans l'éditeur
        placed = "margin_v" in ((montage.style.overrides.get("title_bar") or {}) if montage is not None else {})
        tpl = tpl.model_copy(update={"title_bar": tpl.title_bar.model_copy(
            update={"avoid_faces": False, **({} if placed else {"margin_v": cs.cam_h + cs.title_gap})})})
    elif tpl.layout == "camsplit":
        # pas de webcam trouvée : jeu sur fond flou, centré, sauf là où le montage a choisi un cadrage
        plan = game_everywhere(plan, montage.framing if montage else [])
    # passages coupés : seulement les images gardées ; mots et bandes recalés sur le clip coupé
    src_frames = plan.frames
    skip = removed_frames(plan, montage.cuts) if montage is not None else []
    plan = cut_plan(plan, skip)
    words = remap_words(words, plan.start, plan.fps, skip)
    bands = []
    for b in montage.bands if montage else ():
        span = remap_span(b.start, b.end, plan.start, plan.fps, skip)
        if span is not None:
            bands.append(b.model_copy(update={"start": span[0], "end": span[1]}))
    band = title_band(plan, title, tpl, face_frac)
    first_cut = plan.shots[1].a / plan.fps if len(plan.shots) > 1 else None
    boxes: dict = {}
    ass = build_ass(words, plan.start, plan.end - plan.start, title, tpl, plan.seams(), band=band,
                    hook_keyword=keyword, first_cut=first_cut, bands=bands, boxes=boxes)
    hook = plan_hook(words, plan.start, tpl, keyword, first_cut)
    return RenderInputs(plan, words, tpl, ctx.template_name, title, keyword, band, first_cut, ass, hook, montage,
                        face_frac, cam, GameLayout(tpl.game_band.frac, tpl.game_band.offset_y), skip, src_frames,
                        boxes)


def check_analysed(clip: Clip, montage: Montage | None) -> None:
    """Contrôle côté serveur, avant de réserver un GPU : clip analysé et bornes du montage dans la plage analysée."""
    plan = read_plan_key(clip.plan_path)
    if plan is None:
        raise NeedsAnalysis("clip pas encore analysé")
    if montage is not None and not plan_fits(plan, montage, montage.trim.start, montage.trim.end):
        raise NeedsAnalysis("bornes ou suivis du montage pas encore analysés")


def prepare(s: Session, clip: Clip, template_name: str | None, montage: Montage | None) -> RenderInputs:
    """Entrées du rendu lues en base (aperçu de l'éditeur) ; un clip pas encore analysé passe avant le modèle."""
    if not clip.plan_path:
        raise NeedsAnalysis("clip pas encore analysé")
    return prepare_from(context_for(s, clip, template_name, montage))
