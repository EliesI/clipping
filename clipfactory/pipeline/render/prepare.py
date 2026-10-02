"""Entrées du rendu d'un clip, montage compris : partagées par le worker et l'aperçu de l'éditeur, pour que
l'aperçu affiche exactement l'ASS du rendu final."""
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.config import TemplateConfig, load_framing
from clipfactory.db.models import Clip, Template
from clipfactory.errors import PermanentError
from clipfactory.montage.apply import (
    apply_framing, covers, effective_keyword, effective_template, effective_title, effective_words, slice_plan,
)
from clipfactory.montage.model import Montage
from clipfactory.pipeline.analyze.plan import ClipPlan
from clipfactory.pipeline.render.band import title_band
from clipfactory.pipeline.render.frame import CamLayout
from clipfactory.pipeline.render.subtitles import HookTiming, build_ass, plan_hook
from clipfactory.pipeline.words import Word, load_transcript
from clipfactory.settings import get_settings
from clipfactory.storage import video_dir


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


def prepare(s: Session, clip: Clip, template_name: str | None, montage: Montage | None) -> RenderInputs:
    if not clip.plan_path:
        raise NeedsAnalysis("clip pas encore analysé")
    plan = ClipPlan.model_validate_json(Path(clip.plan_path).read_text(encoding="utf-8"))
    if montage is not None:
        if not covers(plan, montage.trim.start, montage.trim.end):
            raise NeedsAnalysis("bornes du montage hors de la plage analysée")
        plan = apply_framing(slice_plan(plan, montage.trim.start, montage.trim.end), montage.framing)
    elif plan.start < clip.start_s - 1 / plan.fps or plan.end > clip.end_s + 1 / plan.fps:
        # plan élargi par une analyse enchaînée puis montage effacé : l'automatique reste aux bornes du clip
        plan = slice_plan(plan, max(plan.start, clip.start_s), min(plan.end, clip.end_s))
    name = montage.style.template if montage else (template_name or clip.video.profile.template.name)
    row = s.scalar(select(Template).where(Template.name == name))
    if row is None:
        raise PermanentError(f"modèle de style inconnu : {name}")
    tpl = effective_template(row.config, montage)
    all_words = load_transcript(video_dir(clip.video_id) / "transcript.json")["words"]
    words = effective_words(all_words, montage, plan.start, plan.end)
    title = effective_title(clip.moment.title_idea, montage)
    keyword = effective_keyword(clip.hook_keyword, montage)
    face_frac = load_framing(get_settings().config_dir).stack_face_frac
    cam = None
    if tpl.layout == "camsplit" and clip.video.cam_box:
        cs = tpl.camsplit
        cam = CamLayout(tuple(clip.video.cam_box), cs.cam_h, cs.sharpen)
        # titre posé en haut de la zone jeu, par-dessus l'image (jamais de bandeau réservé)
        tpl = tpl.model_copy(update={"title_bar": tpl.title_bar.model_copy(
            update={"margin_v": cs.cam_h + cs.title_gap, "avoid_faces": False})})
    band = title_band(plan, title, tpl, face_frac)
    first_cut = plan.shots[1].a / plan.fps if len(plan.shots) > 1 else None
    ass = build_ass(words, plan.start, plan.end - plan.start, title, tpl, plan.seams(), band=band,
                    hook_keyword=keyword, first_cut=first_cut, bands=montage.bands if montage else ())
    hook = plan_hook(words, plan.start, tpl, keyword, first_cut)
    return RenderInputs(plan, words, tpl, name, title, keyword, band, first_cut, ass, hook, montage, face_frac, cam)
