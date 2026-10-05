from clipfactory.moments.config import VoiceCfg
from clipfactory.moments.voice import is_clip_request, voice_peaks


def _words(text: str, start: float = 100.0) -> list[dict]:
    return [{"w": " " + w, "s": start + i * 0.3, "e": start + i * 0.3 + 0.25, "p": 0.9}
            for i, w in enumerate(text.split())]


def test_request_covers_the_minute_before():
    words = _words("Clippez ça !", 120.0) + _words("une éclipse", 300.0)
    peaks = voice_peaks(words, VoiceCfg(lookback_s=60))
    assert [(p.t, p.span, p.detail) for p in peaks] == [(60.0, 60.0, "« clippez ça »")]


REQUESTS = ["Clippez ça !", "clippez", "clippe ça frérot", "clip ça", "clip ce moment", "clipe-moi ça",
            "faut clipper ça", "il faut le clip", "quelqu'un clip", "vous pouvez clipper", "allez clippez",
            "faites un clip", "faites-en un clip", "mets ça en clip", "mettez-le en clip", "clip it", "clip that",
            "CLIP !", "Clip, clip, clip !", "clippe !", "clip clip", "oh putain clip"]
NOUNS = ["mon secret pour les clips TikTok", "j'ai vu ton clip d'hier", "un clip de spectateur", "mes clips",
         "les clips de la semaine", "regarde ce clip", "le clip a fait 2000 vues", "je clippe tous les jours",
         "c'est pas un clip", "une éclipse", "clips", "allez voir mes clips sur TikTok", "tu peux regarder le clip",
         "va voir le clip", "met le clip en pause", "regarde ce clip !"]


def test_requests_are_detected():
    for text in REQUESTS:
        assert voice_peaks(_words(text), VoiceCfg()), text


def test_noun_uses_are_ignored():
    for text in NOUNS:
        assert not voice_peaks(_words(text), VoiceCfg()), text


def test_is_clip_request_looks_at_neighbours():
    tokens = ["mets", "ça", "en", "clip"]
    assert is_clip_request(tokens, 3) and not is_clip_request(["les", "clips"], 1)
