"""Signal « clippez ça » : le streamer demande un clip (clip, clippez, faites un clip…) ; le moment visé est juste avant."""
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
            peaks.append(Peak(max(0.0, w["s"] - cfg.delay_s), 1.0, VOICE, f"« {token} »"))
    return sorted(peaks, key=lambda p: p.t)
