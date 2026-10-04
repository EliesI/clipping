"""Signal « clippez ça » : le streamer demande un clip (clip, clippez, faites un clip…) ; le moment visé est dans la
minute qui précède (le pic couvre ces 60 s)."""
import re

from clipfactory.moments.config import VoiceCfg
from clipfactory.moments.peaks import VOICE, Peak
from clipfactory.pipeline.words import Word

STRIP = re.compile(r"[^\w]+")


def voice_peaks(words: list[Word], cfg: VoiceCfg) -> list[Peak]:
    pattern = re.compile(cfg.pattern)
    peaks = []
    for w in words:
        token = STRIP.sub("", w["w"]).lower()
        if pattern.match(token):
            start = max(0.0, w["s"] - cfg.lookback_s)
            peaks.append(Peak(start, 1.0, VOICE, f"« {token} »", span=w["s"] - start))
    return sorted(peaks, key=lambda p: p.t)
