"""Bandeau titre : réservé en haut de l'image seulement quand un visage passerait sous le titre."""
from clipfactory.config import TemplateConfig
from clipfactory.pipeline.analyze.plan import ClipPlan
from clipfactory.pipeline.render.frame import face_top_out
from clipfactory.pipeline.render.subtitles import clean_title, layout_title


def title_bottom(title: str, tpl: TemplateConfig, out_w: int = 1080) -> int:
    """Bas du bandeau blanc du titre, en pixels de sortie (libass : une ligne = la taille de police)."""
    tb = tpl.title_bar
    text, size, _ = layout_title(clean_title(title, tpl.uppercase), tb, out_w)
    return tb.margin_v + (text.count("\\N") + 1) * size + tb.box_padding


def title_band(plan: ClipPlan, title: str | None, tpl: TemplateConfig, face_frac: float,
               out_w: int = 1080, out_h: int = 1920) -> int:
    """Hauteur du bandeau (0 : pas de bandeau) : il faut qu'un visage passe sous le titre plus de
    `avoid_faces_s` secondes en tout pour sacrifier le plein écran."""
    tb = tpl.title_bar
    if not (tb.enabled and tb.avoid_faces and title and title.strip()):
        return 0
    bottom = title_bottom(title, tpl, out_w)
    hidden = 0
    for i in range(plan.frames):
        shot, k = plan.locate(i)
        top = face_top_out(shot, k, plan.src_w, plan.src_h, face_frac, out_w, out_h)
        hidden += top is not None and top < bottom + tb.face_gap
    if hidden / plan.fps <= tb.avoid_faces_s:
        return 0
    return (bottom + tb.face_gap + 1) // 2 * 2
