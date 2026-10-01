"""Bandeau titre : réservé en haut de l'image seulement quand un visage passerait sous le titre."""
from clipfactory.config import TemplateConfig
from clipfactory.pipeline.analyze.plan import ClipPlan
from clipfactory.pipeline.render.frame import face_top_out
from clipfactory.pipeline.render.subtitles import clean_title, layout_title


def title_text_height(title: str, tpl: TemplateConfig, out_w: int = 1080) -> int:
    """Hauteur du texte du titre en pixels de sortie (libass : une ligne = la taille de police)."""
    text, size, _ = layout_title(clean_title(title, tpl.uppercase), tpl.title_bar, out_w)
    return (text.count("\\N") + 1) * size


def title_bottom(title: str, tpl: TemplateConfig, out_w: int = 1080) -> int:
    """Bas du cadre blanc du titre à sa place normale, en pixels de sortie."""
    tb = tpl.title_bar
    return tb.margin_v + title_text_height(title, tpl, out_w) + tb.box_padding


def title_band(plan: ClipPlan, title: str | None, tpl: TemplateConfig, face_frac: float,
               out_w: int = 1080, out_h: int = 1920) -> int:
    """Hauteur du bandeau (0 : pas de bandeau), juste celle du titre : il faut qu'un visage passe sous le titre
    à sa place normale plus de `avoid_faces_s` secondes en tout pour sacrifier le plein écran."""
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
    return (title_text_height(title, tpl, out_w) + 2 * (tb.box_padding + tb.band_padding) + 1) // 2 * 2


def title_zone(title: str | None, tpl: TemplateConfig, band: int, out_w: int = 1080) -> tuple[int, int] | None:
    """Zone verticale (haut, bas) du cadre blanc du titre en sortie, pour la vidéo de debug."""
    tb = tpl.title_bar
    if not (tb.enabled and title and title.strip()):
        return None
    if band:
        return 0, band
    return tb.margin_v - tb.box_padding, title_bottom(title, tpl, out_w)
