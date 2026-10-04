from clipfactory.moments.config import VoiceCfg
from clipfactory.moments.voice import voice_peaks


def test_clip_words_cover_the_minute_before():
    words = [{"w": " Clippez", "s": 120.0, "e": 120.5, "p": 0.9}, {"w": " ça!", "s": 120.5, "e": 120.8, "p": 0.9},
             {"w": " éclipse", "s": 300.0, "e": 300.5, "p": 0.9}, {"w": " clip.", "s": 10.0, "e": 10.4, "p": 0.9}]
    peaks = voice_peaks(words, VoiceCfg(lookback_s=60))
    assert [(p.t, p.span, p.detail) for p in peaks] == [(0.0, 10.0, "« clip »"), (60.0, 60.0, "« clippez »")]
