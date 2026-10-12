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
from clipfactory.pipeline.render.prepare import (
    NeedsAnalysis, PrepareContext, check_analysed, context_for, prepare_from,
)
from clipfactory.pipeline.render.sfx import build_sfx, write_wav
from clipfactory.pipeline.steps import run_local
from clipfactory.settings import get_settings
from clipfactory.queue import utcnow
from clipfactory.storage import asset_key, debug_key, render_key, source_key, subs_key
from clipfactory.workspace import Workspace


def _fetch_assets(ws: Workspace, montage: Montage | None, video_id: int, clip_id: int) -> dict[str, Path]:
    """Copies locales des fichiers importés cités par le montage."""
    if montage is None:
        return {}
    out = {}
    for name in sorted({it.asset for it in [*montage.broll, *montage.music, *montage.overlays] if it.asset}):
        try:
            out[name] = ws.fetch(asset_key(video_id, clip_id, name))
        except blobstore.StorageNotFound as e:
            raise PermanentError(f"fichier importé introuvable : {name}") from e
    return out


def _montage_layers(montage: Montage | None, assets: dict[str, Path], span,
                    fps_str: str) -> tuple[list[BrollLayer], list[AudioLayer]]:
    """Calques du montage (B-roll, musiques, son du B-roll), en temps relatifs au début du clip (coupé).
    `span(start, end)` : intervalle source → intervalle du clip, None s'il est entièrement coupé."""
    if montage is None:
        return [], []
    broll, layers, sounds = [], [], []
    for m in montage.music:
        if (sp := span(m.start, m.end)) is not None:
            layers.append(AudioLayer(assets[m.asset], *sp, m.offset, m.volume, True))
    for b in montage.broll:
        if (sp := span(b.start, b.end)) is not None:
            broll.append(BrollLayer(assets[b.asset], *sp, b.fit, b.offset, fps_str))
            # son du B-roll : seulement s'il a une piste audio (une image ou une vidéo muette n'en a pas)
            if b.sound and has_audio(assets[b.asset]):
                sounds.append(AudioLayer(assets[b.asset], *sp, b.offset, 1.0, False))
    return broll, layers + sounds


def build_inputs(s: Session, task: Task) -> dict:
    settings = get_settings()
    clip = s.get(Clip, task.clip_id)
    video = clip.video
    if video.source_expired_at is not None or not blobstore.exists(source_key(video.id)):
        raise PermanentError("vidéo source supprimée (rétention) : impossible de refaire le rendu")
    name = task.payload.get("template") or video.profile.template.name
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", name):
        raise PermanentError(f"nom de modèle de style invalide: {name}")
    if s.scalar(select(Template).where(Template.name == name)) is None:
        raise PermanentError(f"modèle de style inconnu : {name}")
    montage, _ = get_montage(s, clip.id)
    try:
        check_analysed(clip, montage)
    except NeedsAnalysis as e:
        raise PermanentError("bornes non analysées : relancer l'analyse") from e
    ctx = context_for(s, clip, name, montage)   # avec un montage : son modèle
    # encodeur et vidéos de debug décidés par le serveur : même rendu sur n'importe quelle machine
    return {"ctx": ctx.model_dump(mode="json"), "encoder": settings.encoder, "debug_videos": settings.debug_videos}


def compute(inputs: dict, ws: Workspace) -> dict:
    settings = get_settings()
    ctx = PrepareContext.model_validate(inputs["ctx"])
    try:
        inp = prepare_from(ctx)
    except NeedsAnalysis as e:
        raise PermanentError("bornes non analysées : relancer l'analyse") from e
    name, montage = inp.template_name, inp.montage
    plan, tpl, face_frac, band, hook = inp.plan, inp.tpl, inp.face_frac, inp.band, inp.hook
    key = render_key(ctx.video_id, ctx.clip_id, name)
    src = ws.fetch(source_key(ctx.video_id))
    assets = _fetch_assets(ws, montage, ctx.video_id, ctx.clip_id)
    broll, layers = _montage_layers(montage, assets, inp.out_span,
                                    plan.fps_str)
    ass_path = ws.path(f"subs-{name}.ass")
    ass_path.write_text(inp.ass, encoding="utf-8")
    sfx_path = None
    if hook and tpl.hook.sfx:
        sfx_path = ws.path(f"sfx-{name}.wav")
        write_wav(sfx_path, build_sfx(plan.end - plan.start, hook.switches, hook.end, tpl.hook,
                                      settings.assets_dir / "sfx", seed=int(round(plan.start * 1000))))
    dst = ws.path(f"{name}.mp4")
    dbg = ws.path(f"debug-{name}.mp4") if inputs["debug_videos"] else None
    render_clip(src, plan, ass_path, dst, inputs["encoder"], face_frac, grade=tpl.grade, band=band,
                debug_dst=dbg, title_zone=title_zone(inp.title, tpl, band),
                sfx_path=sfx_path, broll=broll, audio_layers=layers,
                voice_volume=montage.voice_volume if montage else 1.0, cam=inp.cam, game=inp.game,
                skip=inp.skip or (), src_frames=inp.src_frames,
                overlays=[{**o.model_dump(), "path": str(assets[o.asset]) if o.asset else None}
                          for o in montage.overlays] if montage else ())
    duration, size = probe(dst).duration, dst.stat().st_size
    ws.publish(dst, key, "video/mp4")
    ws.publish(ass_path, subs_key(ctx.video_id, ctx.clip_id, name), "text/plain")
    if dbg is not None and dbg.exists():
        ws.publish(dbg, debug_key(ctx.video_id, ctx.clip_id, name), "video/mp4")
    return {"template": name, "key": key, "duration_s": duration, "size_bytes": size}


def apply_result(s: Session, task: Task, result: dict) -> None:
    tpl_row = s.scalar(select(Template).where(Template.name == result["template"]))
    if tpl_row is None:
        raise PermanentError(f"modèle de style inconnu : {result['template']}")
    row = s.scalar(select(Render).where(Render.clip_id == task.clip_id, Render.template_id == tpl_row.id))
    row = row or Render(clip_id=task.clip_id, template_id=tpl_row.id)
    row.path, row.duration_s, row.size_bytes, row.created_at = (result["key"], result["duration_s"],
                                                                result["size_bytes"], utcnow())
    s.add(row)
    s.flush()


def render(s: Session, task: Task) -> None:
    run_local(s, task, build_inputs, compute, apply_result)
