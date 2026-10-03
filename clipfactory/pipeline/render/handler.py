"""Étape render : un fichier par couple (clip, modèle de style). Changer de modèle ne relance que cette étape."""
import re
from contextlib import ExitStack
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.db.models import Clip, Render, Task, Template
from clipfactory.errors import PermanentError
from clipfactory.media import has_audio, probe
from clipfactory.montage.model import Montage
from clipfactory.montage.store import get_montage
from clipfactory.pipeline.render.audio import AudioLayer
from clipfactory.pipeline.render.band import title_zone
from clipfactory.pipeline.render.broll import BrollLayer
from clipfactory.pipeline.render.encode import render_clip
from clipfactory.pipeline.render.prepare import NeedsAnalysis, prepare
from clipfactory.pipeline.render.sfx import build_sfx, write_wav
from clipfactory.settings import get_settings
from clipfactory.storage import assets_dir, atomic_path, atomic_write_text, clip_dir, video_dir


def _montage_layers(montage: Montage | None, folder: Path, t0: float,
                    fps_str: str) -> tuple[list[BrollLayer], list[AudioLayer]]:
    """Calques du montage (B-roll, musiques, son du B-roll), en temps relatifs au début du clip."""
    if montage is None:
        return [], []
    for it in [*montage.broll, *montage.music]:
        if not (folder / it.asset).is_file():
            raise PermanentError(f"fichier importé introuvable : {it.asset}")
    broll = [BrollLayer(folder / b.asset, b.start - t0, b.end - t0, b.fit, b.offset, fps_str)
             for b in montage.broll]
    layers = [AudioLayer(folder / m.asset, m.start - t0, m.end - t0, m.offset, m.volume, True)
              for m in montage.music]
    # son du B-roll : seulement s'il a une piste audio (une image ou une vidéo muette n'en a pas)
    layers += [AudioLayer(folder / b.asset, b.start - t0, b.end - t0, b.offset, 1.0, False)
               for b in montage.broll if b.sound and has_audio(folder / b.asset)]
    return broll, layers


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
    montage, _ = get_montage(s, clip.id)
    try:
        inp = prepare(s, clip, name, montage)
    except NeedsAnalysis as e:
        raise PermanentError("bornes non analysées : relancer l'analyse") from e
    if montage is not None:
        name = inp.template_name
        tpl_row = s.scalar(select(Template).where(Template.name == name))
    broll, layers = _montage_layers(montage, assets_dir(video.id, clip.id), inp.plan.start, inp.plan.fps_str)
    plan, tpl, face_frac, band = inp.plan, inp.tpl, inp.face_frac, inp.band
    cdir = clip_dir(video.id, clip.id)
    ass_path = cdir / f"subs-{name}.ass"
    atomic_write_text(ass_path, inp.ass)
    sfx_path = None
    hook = inp.hook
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
                    debug_dst=dbg_tmp, title_zone=title_zone(inp.title, tpl, band),
                    sfx_path=sfx_path, broll=broll, audio_layers=layers,
                    voice_volume=montage.voice_volume if montage else 1.0, cam=inp.cam)
    row = s.scalar(select(Render).where(Render.clip_id == clip.id, Render.template_id == tpl_row.id))
    row = row or Render(clip_id=clip.id, template_id=tpl_row.id)
    row.path, row.duration_s, row.size_bytes = str(dst), probe(dst).duration, dst.stat().st_size
    s.add(row)
    s.flush()
