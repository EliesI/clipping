import numpy as np
import pytest

from clipfactory.errors import PermanentError
from clipfactory.db.models import Clip, Moment, TaskKind
from clipfactory.pipeline.refine import cut_windows, quietest_time, refine
from clipfactory.queue import enqueue
from clipfactory.storage import source_key, transcript_key
from tests.helpers import put_json, put_test_video

pytestmark = pytest.mark.video

SR = 16000


def tone_with_silence(total_s, silence):
    t = np.arange(int(total_s * SR)) / SR
    a = 0.5 * np.sin(2 * np.pi * 440 * t).astype(np.float32)
    a[int(silence[0] * SR):int(silence[1] * SR)] = 0
    return a


def test_quietest_time_picks_silence_on_a_frame():
    audio = tone_with_silence(3.0, (1.00, 1.12))
    t = quietest_time(audio, SR, t0=0.0, lo=0.90, hi=1.20, fps=25, fallback=0.9)
    assert 1.0 < t < 1.12 and abs(t * 25 - round(t * 25)) < 1e-9


def test_quietest_time_with_offset_audio():
    audio = tone_with_silence(1.0, (0.40, 0.52))  # extrait qui commence à t0 = 10 s
    assert 10.40 < quietest_time(audio, SR, t0=10.0, lo=10.2, hi=10.7, fps=25, fallback=10.2) < 10.52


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


def test_refine_handler_cuts_in_silence(session, video, data_dir, tmp_path):
    src = put_test_video(source_key(video.id), tmp_path, seconds=4,
                         audio_filter="volume=enable='between(t,1.0,1.12)':volume=0")
    assert src.exists()
    video.fps, video.duration_s = 25.0, 4.0
    put_json(transcript_key(video.id), {"words": words()})
    m = Moment(video_id=video.id, start_s=1.14, end_s=2.6, score=8, hook="", reason="", title_idea="",
               flags=[], selected=True, prompt_version="select/v1")
    clip = Clip(video_id=video.id, moment=m, start_s=1.14, end_s=2.6)
    session.add(clip)
    session.flush()
    refine(session, enqueue(session, TaskKind.REFINE, clip_id=clip.id))
    assert 1.0 < clip.start_s < 1.14
    assert 2.55 <= clip.end_s <= 3.0
    assert clip.start_s < clip.end_s
    for t in (clip.start_s, clip.end_s):
        assert abs(t * 25 - round(t * 25)) < 1e-9


def make_clip(session, video, data_dir, ws, start, end, fps=25.0, duration=4.0, source=True):
    if source:
        put_test_video(source_key(video.id), data_dir, seconds=4)
    video.fps, video.duration_s = fps, duration
    put_json(transcript_key(video.id), {"words": ws})
    m = Moment(video_id=video.id, start_s=start, end_s=end, score=8, hook="", reason="", title_idea="",
               flags=[], selected=True, prompt_version="select/v1")
    clip = Clip(video_id=video.id, moment=m, start_s=start, end_s=end)
    session.add(clip)
    session.flush()
    return clip


def test_quietest_time_inverted_window_returns_fallback():
    audio = tone_with_silence(3.0, (1.00, 1.12))
    assert quietest_time(audio, SR, 0.0, lo=1.2, hi=1.0, fps=25, fallback=0.96) == 0.96


def test_quietest_time_window_without_frame_returns_fallback():
    audio = tone_with_silence(3.0, (1.00, 1.12))
    assert quietest_time(audio, SR, 0.0, lo=1.005, hi=1.03, fps=25, fallback=0.96) == 0.96


def test_refine_clip_from_start_and_to_end_of_video(session, video, data_dir):
    ws = [{"w": " a", "s": 0.0, "e": 1.0, "p": 1}, {"w": " b", "s": 1.1, "e": 2.0, "p": 1}]
    clip = make_clip(session, video, data_dir, ws, 0.0, 2.0, duration=2.0)
    refine(session, enqueue(session, TaskKind.REFINE, clip_id=clip.id))
    assert 0.0 <= clip.start_s <= 0.02 + 1e-9
    assert 1.95 <= clip.end_s <= 2.0 and clip.start_s < clip.end_s


def test_refine_overlapping_words_uses_frame_fallback(session, video, data_dir):
    ws = [{"w": " a", "s": 0.2, "e": 1.5, "p": 1}, {"w": " b", "s": 1.14, "e": 2.0, "p": 1}]
    clip = make_clip(session, video, data_dir, ws, 1.14, 2.0)
    refine(session, enqueue(session, TaskKind.REFINE, clip_id=clip.id))
    assert clip.start_s <= 1.14 and clip.start_s < clip.end_s
    assert abs(clip.start_s * 25 - round(clip.start_s * 25)) < 1e-9


def test_refine_keeps_bounds_if_end_not_after_start(session, video, data_dir, monkeypatch):
    ws = [{"w": " a", "s": 0.2, "e": 1.0, "p": 1}, {"w": " b", "s": 1.1, "e": 2.0, "p": 1}]
    clip = make_clip(session, video, data_dir, ws, 1.1, 2.0)
    times = iter([1.5, 1.2])  # début raffiné 1.5, fin raffinée 1.2 : incohérent
    monkeypatch.setattr("clipfactory.pipeline.refine.quietest_time", lambda *a, **k: next(times))
    refine(session, enqueue(session, TaskKind.REFINE, clip_id=clip.id))
    assert (clip.start_s, clip.end_s) == (1.1, 2.0)


def test_refine_end_before_start_clip_gets_coherent_bounds(session, video, data_dir):
    ws = [{"w": " a", "s": 0.2, "e": 1.0, "p": 1}, {"w": " b", "s": 1.1, "e": 2.0, "p": 1}]
    clip = make_clip(session, video, data_dir, ws, 1.1, 0.5)
    refine(session, enqueue(session, TaskKind.REFINE, clip_id=clip.id))
    assert clip.start_s < clip.end_s


@pytest.mark.parametrize("ws,fps,duration", [([], 25.0, 4.0), ([{"w": " a", "s": 0.2, "e": 1.0, "p": 1}], None, 4.0),
                                             ([{"w": " a", "s": 0.2, "e": 1.0, "p": 1}], 25.0, None)])
def test_refine_permanent_error_on_missing_data(session, video, data_dir, ws, fps, duration):
    clip = make_clip(session, video, data_dir, ws, 0.2, 1.0, fps=fps, duration=duration, source=False)
    with pytest.raises(PermanentError):
        refine(session, enqueue(session, TaskKind.REFINE, clip_id=clip.id))


def touching_words():
    # horodatages Whisper collés (fin d'un mot = début du suivant) alors que l'audio a de vraies pauses
    return [{"w": " a", "s": 0.2, "e": 1.0, "p": 1}, {"w": " b", "s": 1.0, "e": 2.0, "p": 1},
            {"w": " c", "s": 2.0, "e": 3.0, "p": 1}]


def test_cut_windows_widen_when_words_touch():
    (a0, a1), (b0, b1) = cut_windows(touching_words(), 1, 1, duration=4.0)
    assert (a0, a1) == (0.7, 1.02)            # jusqu'à 0.3 s avant (le milieu du mot précédent est plus tôt)
    assert (b0, b1) == (1.95, 2.4)            # jusqu'à 0.4 s après
    (_, _), (_, b1) = cut_windows(touching_words()[:2] + [{"w": " c", "s": 2.0, "e": 2.2, "p": 1}], 1, 1, 4.0)
    assert b1 == 2.08                         # jamais au-delà du milieu du mot suivant (2.1) : il reste hors du clip


def test_cut_never_takes_half_of_a_short_neighbour_word():
    # cas réel (clip 10) : « code. » [333.56-333.72] collé à « Numéro » [333.78] ; couper à 333.64 faisait
    # entrer « code. » dans les sous-titres du clip
    ws = [{"w": " de", "s": 333.38, "e": 333.56, "p": 1}, {"w": " code.", "s": 333.56, "e": 333.72, "p": 1},
          {"w": " Numéro", "s": 333.78, "e": 333.92, "p": 1}, {"w": " 1.", "s": 333.92, "e": 334.12, "p": 1}]
    (a0, a1), _ = cut_windows(ws, 2, 3, duration=400.0)
    assert a0 > (333.56 + 333.72) / 2 and a1 == 333.8


def test_refine_finds_real_pause_when_words_touch(session, video, data_dir):
    put_test_video(source_key(video.id), data_dir, seconds=4,
                   audio_filter="volume=enable='between(t,0.70,0.85)+between(t,2.15,2.30)':volume=0")
    clip = make_clip(session, video, data_dir, touching_words(), 1.0, 2.0, source=False)
    refine(session, enqueue(session, TaskKind.REFINE, clip_id=clip.id))
    assert 0.70 < clip.start_s < 0.85      # l'ancienne fenêtre [0.95, 1.02] coupait dans le son
    assert 2.15 < clip.end_s < 2.30        # l'ancienne fenêtre [1.95, 2.05] coupait dans le son



def test_refine_starts_from_the_moment_not_a_previous_adjustment(session, video, data_dir):
    # début du clip déjà déplacé près du mot précédent (ancien ajustement) : refine repart du moment (mot « b »)
    put_test_video(source_key(video.id), data_dir, seconds=4,
                   audio_filter="volume=enable='between(t,0.70,0.85)+between(t,2.15,2.30)':volume=0")
    clip = make_clip(session, video, data_dir, touching_words(), 1.0, 2.0, source=False)
    clip.start_s = 0.3
    refine(session, enqueue(session, TaskKind.REFINE, clip_id=clip.id))
    assert 0.70 < clip.start_s < 0.85


def test_clip_covering_the_whole_short_source_is_kept_even_without_words(session, profile, store, tmp_path):
    from clipfactory.db.models import Clip, Moment, Task, Video
    v = Video(profile_id=profile.id, fps=30.0, duration_s=30.0)
    session.add(v)
    session.flush()
    m = Moment(video_id=v.id, start_s=0.0, end_s=30.0, score=5, hook="", reason="", title_idea="t", flags=[],
               selected=True, prompt_version="x")
    c = Clip(video_id=v.id, moment=m, start_s=0.0, end_s=30.0)
    session.add_all([m, c])
    session.flush()
    t = Task(kind="refine", clip_id=c.id)
    session.add(t)
    session.flush()
    from clipfactory.pipeline.refine import refine
    refine(session, t)                                          # pas de transcription lue : aucun mot requis
    assert (c.start_s, c.end_s) == (0.0, 30.0)
