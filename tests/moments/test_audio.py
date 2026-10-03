from clipfactory.moments.audio import audio_peaks, parse_ebur128
from clipfactory.moments.config import AudioCfg


def test_shout_is_a_peak():
    lufs = [-30.0] * 600
    lufs[300:303] = [-15.0, -14.0, -16.0]
    peaks = audio_peaks(lufs, AudioCfg(min_lu=8))
    assert len(peaks) == 1 and peaks[0].t == 301 and "son +16" in peaks[0].detail


def test_sound_coming_back_after_silence_is_not_a_peak():
    lufs = [-70.0] * 300 + [-30.0] * 300                   # micro coupé puis reprise normale
    assert audio_peaks(lufs, AudioCfg(min_lu=8)) == []


def test_parse_ebur128_averages_per_second():
    stderr = ("[Parsed_ebur128_0 @ 0x1] t: 0.1  TARGET:-23 LUFS    M: -30.0 S:-120.7     I: -70.0 LUFS\n"
              "[Parsed_ebur128_0 @ 0x1] t: 0.5  TARGET:-23 LUFS    M: -30.0 S:-120.7     I: -70.0 LUFS\n"
              "[Parsed_ebur128_0 @ 0x1] t: 1.2  TARGET:-23 LUFS    M: -20.0 S:-120.7     I: -70.0 LUFS\n")
    assert parse_ebur128(stderr) == [-30.0, -20.0]
