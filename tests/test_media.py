import json
import subprocess

import numpy as np
import pytest

from clipfactory import media
from clipfactory.media import probe, read_audio, read_frames
from tests.helpers import make_test_video, make_vfr_video

pytestmark = pytest.mark.video


@pytest.fixture
def clip(tmp_path):
    return make_test_video(tmp_path / "v.mp4", seconds=2, size="320x240", fps=25)


def test_probe(clip):
    info = probe(clip)
    assert (info.width, info.height, info.fps_str) == (320, 240, "25/1")
    assert info.fps == 25 and abs(info.duration - 2) < 0.1


def test_read_audio_full(clip):
    a = read_audio(clip)
    assert a.dtype == np.float32 and abs(len(a) - 32000) < 1600 and np.abs(a).max() > 0.1


def test_read_audio_window(clip):
    assert abs(len(read_audio(clip, 0.5, 1.5)) - 16000) < 800


def test_read_frames(clip):
    f = read_frames(clip, 0.0, 1.0, 64, 36)
    assert f.shape[1:] == (36, 64, 3) and 24 <= f.shape[0] <= 26 and f.dtype == np.uint8


def test_probe_unreadable(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    with pytest.raises(subprocess.CalledProcessError):
        probe(bad)


def test_read_frames_forces_constant_rate_on_vfr_source(tmp_path):
    vfr = make_vfr_video(tmp_path / "vfr.mp4")  # 2 s à 12 im/s puis 2 s à 25 im/s
    # sans cadence imposée, ffmpeg sortirait ~12 im/s : l'indice d'image ne correspondrait plus au temps
    assert abs(len(read_frames(vfr, 0.0, 4.0, 32, 24, fps_str="25/1")) - 100) <= 1
    assert abs(len(read_frames(vfr, 1.0, 4.0, 32, 24, fps_str="25/1")) - 75) <= 1


@pytest.mark.parametrize("fmt", [{}, {"duration": "N/A"}])
def test_probe_without_duration_is_unreadable(monkeypatch, fmt):
    # WebM de MediaRecorder, certains MKV : pas de durée dans l'en-tête
    out = json.dumps({"streams": [{"width": 320, "height": 240, "r_frame_rate": "25/1"}], "format": fmt})
    monkeypatch.setattr(media.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=out))
    with pytest.raises(subprocess.CalledProcessError):
        media.probe("http://minio:9000/clipy-test/x.webm")
