"""Étape render : un fichier par couple (clip, modèle de style). Changer de modèle ne relance que cette étape."""
import re
from contextlib import ExitStack
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.config import TemplateConfig, load_framing
from clipfactory.db.models import Clip, Render, Task, Template
from clipfactory.errors import PermanentError
from clipfactory.media import probe
from clipfactory.pipeline.analyze.plan import ClipPlan
from clipfactory.pipeline.render.band import title_band, title_zone
from clipfactory.pipeline.render.encode import render_clip
from clipfactory.pipeline.render.sfx import build_sfx, write_wav
from clipfactory.pipeline.render.subtitles import build_ass, plan_hook
from clipfactory.pipeline.words import load_transcript, words_between
from clipfactory.settings import get_settings
from clipfactory.storage import atomic_path, atomic_write_text, clip_dir, video_dir


def render(s: Session, task: Task) -> None:
    settings = get_settings()
    clip = s.get(Clip, task.clip_id)
    video = clip.video
    src = video_dir(video.id) / "source.mp4"
    if not src.exists():
        raise PermanentError("vidéo source supprimée (rétention) : impossible de refaire le rendu")
    name = task.payload.get("template") or video.profile.template.name
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", name):
        raise PermanentError(f"nom de modèle de style invalide: {name}")
    tpl_row = s.scalar(select(Template).where(Template.name == name))
    if tpl_row is None:
        raise PermanentError(f"modèle de style inconnu : {name}")
    plan = ClipPlan.model_validate_json(Path(clip.plan_path).read_text(encoding="utf-8"))
    words = words_between(load_transcript(video_dir(video.id) / "transcript.json")["words"], plan.start, plan.end)
    cdir = clip_dir(video.id, clip.id)
    ass_path = cdir / f"subs-{name}.ass"
    tpl = TemplateConfig(**tpl_row.config)
    face_frac = load_framing(settings.config_dir).stack_face_frac
    band = title_band(plan, clip.moment.title_idea, tpl, face_frac)
    first_cut = plan.shots[1].a / plan.fps if len(plan.shots) > 1 else None
    atomic_write_text(ass_path, build_ass(words, plan.start, plan.end - plan.start, clip.moment.title_idea,
                                          tpl, plan.seams(), band=band, hook_keyword=clip.hook_keyword,
                                          first_cut=first_cut))
    sfx_path = None
    hook = plan_hook(words, plan.start, tpl, clip.hook_keyword, first_cut)
    if hook and tpl.hook.sfx:
        sfx_path = cdir / f"sfx-{name}.wav"
        track = build_sfx(plan.end - plan.start, hook.switches, hook.end, tpl.hook, settings.assets_dir / "sfx",
                          seed=int(round(plan.start * 1000)))
        with atomic_path(sfx_path) as tmp_sfx:
            write_wav(tmp_sfx, track)
    dst = cdir / "renders" / f"{name}.mp4"
    with ExitStack() as stack:
        tmp = stack.enter_context(atomic_path(dst))
        dbg_tmp = stack.enter_context(atomic_path(cdir / f"debug-{name}.mp4")) if settings.debug_videos else None
        render_clip(src, plan, ass_path, tmp, settings.encoder, face_frac, grade=tpl.grade, band=band,
                    debug_dst=dbg_tmp, title_zone=title_zone(clip.moment.title_idea, tpl, band),
                    sfx_path=sfx_path)
    row = s.scalar(select(Render).where(Render.clip_id == clip.id, Render.template_id == tpl_row.id))
    row = row or Render(clip_id=clip.id, template_id=tpl_row.id)
    row.path, row.duration_s, row.size_bytes = str(dst), probe(dst).duration, dst.stat().st_size
    s.add(row)
    s.flush()
