import numpy as np

from clipfactory.moments.config import FuseCfg, load_config
from clipfactory.moments.fuse import fuse
from clipfactory.moments.peaks import AUDIO, CHAT, COMMUNITY, VOICE, Peak, rolling_median, runs


def test_close_peaks_merge_and_score_adds_kinds():
    cfg = FuseCfg(gap_s=30, pad_s=10, weights={CHAT: 1.0, AUDIO: 0.5, VOICE: 1.0, COMMUNITY: 1.0})
    peaks = [Peak(100, 0.4, CHAT, "chat ×4"), Peak(110, 0.6, AUDIO, "cri"), Peak(500, 0.9, VOICE, "« clippez »")]
    out = fuse(peaks, cfg)
    assert [(c.start, c.end) for c in out] == [(490, 510), (90, 120)]
    assert out[1].score == 0.4 + 0.3
    assert out[1].reasons() == ["chat ×4", "cri"]


def test_blind_mode_drops_community_clips_and_bounds_are_clamped():
    cfg = FuseCfg(gap_s=30, pad_s=20)
    peaks = [Peak(5, 1.0, COMMUNITY, "3 clips"), Peak(8, 0.5, CHAT, "chat ×3")]
    assert [c.reasons() for c in fuse(peaks, cfg, blind=True, duration_s=20)] == [["chat ×3"]]
    assert (fuse(peaks, cfg, duration_s=20)[0].start, fuse(peaks, cfg, duration_s=20)[0].end) == (0, 20)


def test_rolling_median_and_runs():
    x = np.array([1, 1, 9, 1, 1], dtype=float)
    assert rolling_median(x, 3).tolist() == [1, 1, 1, 1, 1]
    assert runs(np.array([0, 1, 1, 0, 1], dtype=bool)) == [(1, 3), (4, 5)]


def test_invalid_config_falls_back(tmp_path, caplog):
    (tmp_path / "moments.yaml").write_text("fuse: pas-un-objet\n")
    assert load_config(tmp_path).fuse.gap_s == 30
    assert "moments.yaml" in caplog.text


def test_candidates_never_span_more_than_max_span():
    cfg = FuseCfg(gap_s=30, pad_s=0, max_span_s=60)
    out = fuse([Peak(t, 0.5, CHAT, "c") for t in range(0, 200, 20)], cfg)
    assert all(c.end - c.start <= 60 for c in out) and len(out) >= 3


def test_a_peak_with_a_span_covers_it():
    out = fuse([Peak(60, 1.0, VOICE, "« clippez »", span=60)], FuseCfg(pad_s=5, max_span_s=60))
    assert [(c.start, c.end) for c in out] == [(55, 125)]
