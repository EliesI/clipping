import subprocess

import cv2
import numpy as np
import pytest

from clipfactory.db.models import TaskKind
from clipfactory.errors import PermanentError
from clipfactory.media import has_audio, iter_frames, probe
from clipfactory.montage.model import Montage
from clipfactory.montage.store import save_montage
from clipfactory.pipeline.render.handler import render
from clipfactory.queue import enqueue
from clipfactory.storage import asset_key, render_key, subs_key
from tests.helpers import make_test_video
from tests.pipeline.render.test_render import setup_clip

pytestmark = pytest.mark.video


def save(session, clip, **data):
    base = {"trim": {"start": 0.5, "end": 2.5}, "style": {"template": "classic"}}
    base.update(data)
    save_montage(session, clip.id, Montage.model_validate(base), expected_version=0)


def test_render_applies_trim_broll_and_band(session, video, data_dir, store):
    clip = setup_clip(session, video, data_dir)
    img = np.zeros((300, 400, 3), np.uint8)
    img[:] = (0, 0, 255)
    cv2.imwrite(str(data_dir / "rouge.png"), img)
    store.put_file(asset_key(video.id, clip.id, "rouge.png"), data_dir / "rouge.png")
    save(session, clip, broll=[{"asset": "rouge.png", "start": 1.0, "end": 1.5}],
         bands=[{"text": "Bande", "start": 0.5, "end": 2.5, "y": 1500}])
    render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id))
    out = data_dir / "out.mp4"
    store.get_file(render_key(video.id, clip.id, "classic"), out)
    assert abs(probe(out).duration - 2.0) < 0.1                      # bornes du montage
    frames = list(iter_frames(out, None, None, 108, 192))
    assert frames[18][96, 54, 2] > 200 and frames[18][96, 54, 0] < 60  # B-roll rouge à 1,25 s (0,75 s du clip)
    assert "Bande" in store.get_bytes(subs_key(video.id, clip.id, "classic")).decode()


def test_missing_asset_is_a_clear_permanent_error(session, video, data_dir, store):
    clip = setup_clip(session, video, data_dir)
    save(session, clip, music=[{"asset": "parti.mp3", "start": 0.5, "end": 2.0}])
    with pytest.raises(PermanentError, match="fichier importé introuvable"):
        render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id))


def test_trim_outside_analysis_is_permanent(session, video, data_dir, store):
    clip = setup_clip(session, video, data_dir)
    save(session, clip, trim={"start": 0.0, "end": 8.0})
    with pytest.raises(PermanentError, match="bornes non analysées"):
        render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id))


def test_has_audio(tmp_path):
    avec = make_test_video(tmp_path / "avec.mp4", seconds=1)
    sans = tmp_path / "sans.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(avec), "-an", "-c:v", "copy", str(sans)], check=True)
    assert has_audio(avec) and not has_audio(sans)


def test_silent_video_broll_with_sound_renders(session, video, data_dir, store):
    # B-roll vidéo sans piste audio mais « son » coché : pas de calque audio, le rendu réussit
    clip = setup_clip(session, video, data_dir)
    avec = make_test_video(data_dir / "assets" / "avec.mp4", seconds=2, size="320x240")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(avec), "-an", "-c:v", "copy",
                    str(data_dir / "assets" / "muet.mp4")], check=True)
    store.put_file(asset_key(video.id, clip.id, "muet.mp4"), data_dir / "assets" / "muet.mp4")
    save(session, clip, broll=[{"asset": "muet.mp4", "start": 1.0, "end": 1.5, "sound": True}])
    render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id))
    store.get_file(render_key(video.id, clip.id, "classic"), data_dir / "out.mp4")
    assert abs(probe(data_dir / "out.mp4").duration - 2.0) < 0.1


def test_render_paints_zones_black_background_and_timed_overlay(session, video, data_dir, store):
    """Zones (spec 2026-10-12) : zone plein cadre réduite au quart haut-gauche sur fond noir ; incrustation de la
    source collée en bas à droite, seulement de 1,0 à 1,5 s."""
    clip = setup_clip(session, video, data_dir)
    save(session, clip, framing=[{"start": 0.5, "end": 2.5, "background": "black",
                                  "zones": [{"role": "main", "dst": [0, 0, 540, 960]}]}],
         overlays=[{"start": 1.0, "end": 1.5, "src": [0, 0, 0.5, 0.5], "dst": [600, 1500, 400, 225]}])
    render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id))
    out = data_dir / "out.mp4"
    store.get_file(render_key(video.id, clip.id, "classic"), out)
    frames = list(iter_frames(out, None, None, 108, 192))
    before, during = frames[6], frames[18]                      # 0,25 s et 0,75 s du clip (0,75 s et 1,25 s source)
    assert before[30:90, 5:50].mean() > 30                      # la zone : l'image de la source
    assert before[150:190, 60:105].mean() < 8                   # hors des zones (sous les sous-titres) : fond noir
    assert during[155:168, 65:95].mean() > 30                   # l'incrustation, pendant sa plage seulement
    assert before[155:168, 65:95].mean() < 8


def test_render_pastes_an_imported_logo_with_its_fade(session, video, data_dir, store):
    clip = setup_clip(session, video, data_dir)
    logo = np.zeros((100, 100, 3), np.uint8)
    logo[:] = (255, 0, 255)                                     # magenta (BGR)
    cv2.imwrite(str(data_dir / "logo.png"), logo)
    store.put_file(asset_key(video.id, clip.id, "logo.png"), data_dir / "logo.png")
    save(session, clip, overlays=[{"start": 0.5, "end": 2.5, "asset": "logo.png", "fade": 0.5,
                                   "dst": [40, 40, 400, 400]}])
    render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id))
    out = data_dir / "out.mp4"
    store.get_file(render_key(video.id, clip.id, "classic"), out)
    frames = list(iter_frames(out, None, None, 108, 192))
    full, start = frames[24], frames[0]                         # 1,0 s du clip (fondu fini) et tout début
    px = full[20, 20].astype(int)
    assert px[0] > 200 and px[1] < 60 and px[2] > 200           # logo magenta, opaque
    assert np.abs(start[20, 20].astype(int) - px).sum() > 90    # au tout début : fondu, pas encore le logo
