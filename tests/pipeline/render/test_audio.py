import subprocess

import numpy as np

from clipfactory.pipeline.render.audio import AudioLayer, audio_graph
from clipfactory.pipeline.render.encode import render_clip
from tests.helpers import make_test_video
from tests.pipeline.render.test_render import plan_for

SR = 48000


def tone(path, freq, seconds):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={seconds}",
                    "-c:a", "libmp3lame", str(path)], check=True)
    return path


def band_level(audio, freq, a, b):
    seg = audio[int(a * SR):int(b * SR)]
    spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
    f = np.fft.rfftfreq(len(seg), 1 / SR)
    return float(spec[(f > freq - 30) & (f < freq + 30)].max())


def audio_of(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def render_with(tmp_path, layers, voice_filter=None):
    src = make_test_video(tmp_path / "src.mp4", seconds=3, size="640x360", audio_filter=voice_filter)
    ass = tmp_path / "subs.ass"
    ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n")
    out = tmp_path / "out.mp4"
    render_clip(src, plan_for(), ass, out, "x264", 0.28, audio_layers=layers)
    return audio_of(out)


def test_graph_lists_inputs_in_order(tmp_path):
    a, b = tmp_path / "m.mp3", tmp_path / "b.mp4"
    inputs, graph = audio_graph(10.0, 1.0, True, [AudioLayer(a, 1, 5, 0, 0.3, True), AudioLayer(b, 2, 4, 1, 1.0, False)])
    assert inputs == ["-i", str(a), "-i", str(b)] and "sidechaincompress" in graph and graph.endswith("[a]")
    assert "[3:a]" in graph and "[4:a]" in graph       # 0 image, 1 voix, 2 effets, 3 et 4 calques


def test_music_is_ducked_under_the_voice(tmp_path):
    # voix (440 Hz) présente de 0 à 1,5 s puis silencieuse ; musique (1000 Hz) sur tout le clip
    music = tone(tmp_path / "m.mp3", 1000, 4)
    out = render_with(tmp_path, [AudioLayer(music, 0.0, 3.0, 0.0, 0.5, True)],
                      voice_filter="volume=enable='gte(t,1.5)':volume=0")
    during, after = band_level(out, 1000, 0.6, 1.3), band_level(out, 1000, 2.0, 2.7)
    assert after > during * 2       # la musique remonte d'au moins 6 dB quand la voix se tait


def test_short_music_leaves_silence_without_shifting(tmp_path):
    music = tone(tmp_path / "m.mp3", 1000, 1)        # 1 s de musique pour un intervalle de 2 s, départ à 0,5 s dedans
    out = render_with(tmp_path, [AudioLayer(music, 1.0, 3.0, 0.5, 0.8, False)])
    assert band_level(out, 1000, 1.05, 1.4) > 1.0    # musique présente au début de l'intervalle
    assert band_level(out, 1000, 0.2, 0.9) < band_level(out, 1000, 1.05, 1.4) / 20   # rien avant
    assert band_level(out, 1000, 1.7, 2.9) < band_level(out, 1000, 1.05, 1.4) / 20   # silence après la fin du fichier
    assert abs(len(out) / SR - 3.0) < 0.1
