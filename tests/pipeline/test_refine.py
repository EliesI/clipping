import json

import numpy as np

from clipfactory.db.models import Clip, Moment, TaskKind
from clipfactory.pipeline.refine import cut_windows, quietest_time, refine
from clipfactory.queue import enqueue
from clipfactory.storage import video_dir
from tests.helpers import make_test_video

SR = 16000


def tone_with_silence(total_s, silence):
    t = np.arange(int(total_s * SR)) / SR
    a = 0.5 * np.sin(2 * np.pi * 440 * t).astype(np.float32)
    a[int(silence[0] * SR):int(silence[1] * SR)] = 0
    return a


def test_quietest_time_picks_silence_on_a_frame():
    audio = tone_with_silence(3.0, (1.00, 1.12))
    t = quietest_time(audio, SR, t0=0.0, lo=0.90, hi=1.20, fps=25)
    assert 1.0 < t < 1.12 and abs(t * 25 - round(t * 25)) < 1e-9


def test_quietest_time_with_offset_audio():
    audio = tone_with_silence(1.0, (0.40, 0.52))  # extrait qui commence à t0 = 10 s
    assert 10.40 < quietest_time(audio, SR, t0=10.0, lo=10.2, hi=10.7, fps=25) < 10.52


def words():
    return [{"w": " a", "s": 0.2, "e": 0.98, "p": 1}, {"w": " b", "s": 1.14, "e": 2.0, "p": 1},
            {"w": " c", "s": 2.02, "e": 2.6, "p": 1}, {"w": " d", "s": 3.2, "e": 3.6, "p": 1}]


def test_cut_windows_respect_neighbours():
    (a0, a1), (b0, b1) = cut_windows(words(), 1, 2, duration=4.0)
    assert (a0, a1) == (0.93, 1.16)           # du mot précédent (0.98 - 0.05) au début du mot (+0.02)
    assert (round(b0, 2), round(b1, 2)) == (2.55, 3.0)  # fin du mot - 0.05 jusqu'à 0.4 s après


def test_cut_windows_clamped_to_video():
    (a0, _), (_, b1) = cut_windows(words(), 0, 3, duration=3.7)
    assert a0 == 0.0 and b1 == 3.7


def test_refine_handler_cuts_in_silence(session, video, data_dir):
    src = make_test_video(video_dir(video.id) / "source.mp4", seconds=4,
                          audio_filter="volume=enable='between(t,1.0,1.12)':volume=0")
    assert src.exists()
    video.fps, video.duration_s = 25.0, 4.0
    (video_dir(video.id) / "transcript.json").write_text(json.dumps({"words": words()}))
    m = Moment(video_id=video.id, start_s=1.14, end_s=2.6, score=8, hook="", reason="", title_idea="",
               flags=[], selected=True, prompt_version="select/v1")
    clip = Clip(video_id=video.id, moment=m, start_s=1.14, end_s=2.6)
    session.add(clip)
    session.flush()
    refine(session, enqueue(session, TaskKind.REFINE, clip_id=clip.id))
    assert 1.0 < clip.start_s < 1.14
    assert 2.55 <= clip.end_s <= 3.0
