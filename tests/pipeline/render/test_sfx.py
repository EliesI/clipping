import subprocess
import wave

import numpy as np

import pytest
from clipfactory.config import Hook
from clipfactory.pipeline.render.hook import glitch_switches
from clipfactory.pipeline.render.sfx import SR, build_sfx, write_wav

pytestmark = pytest.mark.video

HK = Hook(enabled=True, sfx=True, tick_gain=0.5)


def test_glitch_switches_are_irregular_bounded_and_reproducible():
    sw = glitch_switches(1.0, 3.0, 0.02, 0.14, seed=42)
    gaps = np.diff(sw)
    assert sw[0] == 1.0 and sw[-1] < 3.0
    assert gaps.min() >= 0.0195 and gaps.max() <= 0.1405 and gaps.std() > 0.01   # irrégulier, dans les bornes
    assert glitch_switches(1.0, 3.0, 0.02, 0.14, seed=42) == sw                     # même clip : même rythme


def _energy(x, t, w=0.006):
    a, b = int(t * SR), int((t + w) * SR)
    return float(np.abs(x[a:b]).max())


def test_ticks_fall_on_switches_and_impact_hits_at_hook_end(tmp_path):
    boom = np.zeros(SR)          # « impact » de test : un seul pic, 0,5 s après le début du fichier
    boom[int(0.5 * SR)] = 1.0
    write_wav(tmp_path / "boom.wav", boom)
    track = build_sfx(4.0, [1.0, 1.07, 1.2], 2.5, Hook(enabled=True, sfx=True, impact="boom", impact_gain=0.8),
                      tmp_path, seed=1)
    assert len(track) == 4 * SR
    assert all(_energy(track, t) > 0.05 for t in (1.0, 1.07, 1.2))   # un tic à chaque changement de police
    assert _energy(track, 0.5) == 0 and _energy(track, 1.5) == 0      # silence ailleurs
    assert abs(np.argmax(np.abs(track[int(2.3 * SR):])) / SR + 2.3 - 2.5) < 0.002  # coup de l'impact sur la fin


def test_render_clip_mixes_sfx_under_the_voice(tmp_path):
    from tests.helpers import make_test_video
    from tests.pipeline.render.test_render import plan_for
    from clipfactory.pipeline.render.encode import render_clip

    src = make_test_video(tmp_path / "src.mp4", seconds=3, size="640x360")
    ass = tmp_path / "subs.ass"
    ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n")
    clicks = np.zeros(3 * SR)
    clicks[int(1.5 * SR):int(1.52 * SR)] = 0.9
    write_wav(tmp_path / "sfx.wav", clicks)
    render_clip(src, plan_for(), ass, tmp_path / "out.mp4", "x264", 0.28, sfx_path=tmp_path / "sfx.wav")
    render_clip(src, plan_for(), ass, tmp_path / "plain.mp4", "x264", 0.28)

    def audio(p):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(p), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                             capture_output=True, check=True).stdout
        return np.frombuffer(raw, np.float32)
    mixed, plain = audio(tmp_path / "out.mp4"), audio(tmp_path / "plain.mp4")
    assert abs(len(mixed) - len(plain)) < SR * 0.05                  # même durée que la voix
    a, b = int(1.49 * SR), int(1.53 * SR)
    assert np.abs(mixed[a:b] - plain[a:b]).max() > 0.1               # le clic est bien dans le mixage
