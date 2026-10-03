"""Étape render : un fichier par couple (clip, modèle de style). Changer de modèle ne relance que cette étape."""
import re
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory import blobstore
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
from clipfactory.queue import utcnow
from clipfactory.storage import asset_key, debug_key, render_key, source_key, subs_key
from clipfactory.workspace import Workspace, workspace


def _fetch_assets(ws: Workspace, montage: Montage | None, video_id: int, clip_id: int) -> dict[str, Path]:
    """Copies locales des fichiers importés cités par le montage."""
    if montage is None:
        return {}
    out = {}
    for name in sorted({it.asset for it in [*montage.broll, *montage.music]}):
        try:
            out[name] = ws.fetch(asset_key(video_id, clip_id, name))
        except blobstore.StorageNotFound as e:
            raise PermanentError(f"fichier importé introuvable : {name}") from e
    return out


def _montage_layers(montage: Montage | None, assets: dict[str, Path], t0: float,
                    fps_str: str) -> tuple[list[BrollLayer], list[AudioLayer]]:
    """Calques du montage (B-roll, musiques, son du B-roll), en temps relatifs au début du clip."""
    if montage is None:
        return [], []
    broll = [BrollLayer(assets[b.asset], b.start - t0, b.end - t0, b.fit, b.offset, fps_str) for b in montage.broll]
    layers = [AudioLayer(assets[m.asset], m.start - t0, m.end - t0, m.offset, m.volume, True) for m in montage.music]
    # son du B-roll : seulement s'il a une piste audio (une image ou une vidéo muette n'en a pas)
    layers += [AudioLayer(assets[b.asset], b.start - t0, b.end - t0, b.offset, 1.0, False)
               for b in montage.broll if b.sound and has_audio(assets[b.asset])]
    return broll, layers


def render(s: Session, task: Task) -> None:
    settings = get_settings()
    clip = s.get(Clip, task.clip_id)
    video = clip.video
    if video.source_expired_at is not None or not blobstore.exists(source_key(video.id)):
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
    plan, tpl, face_frac, band, hook = inp.plan, inp.tpl, inp.face_frac, inp.band, inp.hook
    key = render_key(video.id, clip.id, name)
    with workspace(task) as ws:
        src = ws.fetch(source_key(video.id))
        broll, layers = _montage_layers(montage, _fetch_assets(ws, montage, video.id, clip.id), plan.start,
                                        plan.fps_str)
        ass_path = ws.path(f"subs-{name}.ass")
        ass_path.write_text(inp.ass, encoding="utf-8")
        sfx_path = None
        if hook and tpl.hook.sfx:
            sfx_path = ws.path(f"sfx-{name}.wav")
            write_wav(sfx_path, build_sfx(plan.end - plan.start, hook.switches, hook.end, tpl.hook,
                                          settings.assets_dir / "sfx", seed=int(round(plan.start * 1000))))
        dst = ws.path(f"{name}.mp4")
        dbg = ws.path(f"debug-{name}.mp4") if settings.debug_videos else None
        render_clip(src, plan, ass_path, dst, settings.encoder, face_frac, grade=tpl.grade, band=band,
                    debug_dst=dbg, title_zone=title_zone(inp.title, tpl, band),
                    sfx_path=sfx_path, broll=broll, audio_layers=layers,
                    voice_volume=montage.voice_volume if montage else 1.0, cam=inp.cam)
        duration, size = probe(dst).duration, dst.stat().st_size
        ws.publish(dst, key, "video/mp4")
        ws.publish(ass_path, subs_key(video.id, clip.id, name), "text/plain")
        if dbg is not None and dbg.exists():
            ws.publish(dbg, debug_key(video.id, clip.id, name), "video/mp4")
    row = s.scalar(select(Render).where(Render.clip_id == clip.id, Render.template_id == tpl_row.id))
    row = row or Render(clip_id=clip.id, template_id=tpl_row.id)
    row.path, row.duration_s, row.size_bytes, row.created_at = key, duration, size, utcnow()
    s.add(row)
    s.flush()
