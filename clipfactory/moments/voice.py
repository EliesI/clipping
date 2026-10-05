"""Signal « clippez ça » : le streamer **demande** un clip (« clippez », « clip ça », « faut clipper », « mets ça en
clip »…) ; le moment visé est dans la minute qui précède (le pic couvre ces 60 s).

On détecte une intention, pas un mot : « les clips TikTok », « ton clip d'hier », « un clip de spectateur » (le mot
employé comme nom, sans verbe de demande autour) ne comptent pas — sinon ce signal, le plus lourd de la note,
remonte des moments où personne ne demande rien."""
import re

from clipfactory.moments.config import VoiceCfg
from clipfactory.moments.peaks import VOICE, Peak
from clipfactory.pipeline.words import Word

TOKEN = re.compile(r"\w+")
CLIP_FORMS = {"clip", "clips", "clippe", "clipe", "clipper", "cliper", "clippez", "clipez"}
IMPERATIVE = {"clippez", "clipez"}                      # adressé au chat : toujours une demande
# verbes et tournures de demande dans les 3 mots qui précèdent (« faut clipper », « mets ça en clip »)
REQUEST_BEFORE = {"faut", "faudrait", "quelqu", "qqun", "quelquun", "pouvez", "peux", "allez", "va", "vas",
                  "faites", "fais", "mets", "mettez", "met", "mettre"}
# complément juste après (« clip ça », « clippe ce moment », « clip it ») : verbe à l'impératif
OBJECT_AFTER = {"ça", "ca", "ce", "le", "la", "les", "moi", "that", "it", "this"}
# déterminant juste avant, sans demande autour : le mot est un nom (« les clips », « ton clip »)
DETERMINER = {"les", "des", "mes", "tes", "ses", "nos", "vos", "un", "une", "le", "la", "ce", "cet", "ces", "du",
              "mon", "ton", "son", "leur", "leurs", "au", "aux"}


def is_clip_request(tokens: list[str], i: int) -> bool:
    """`tokens[i]` (en minuscules) est-il une demande de clip, d'après ses voisins ?"""
    t = tokens[i]
    if t not in CLIP_FORMS:
        return False
    if t in IMPERATIVE:
        return True
    before, after = tokens[max(0, i - 3):i], tokens[i + 1:i + 2]
    if any(b in REQUEST_BEFORE for b in before):
        return True
    if before and before[-1] in DETERMINER:
        return False
    return t != "clips" and bool(after) and after[0] in OBJECT_AFTER


def voice_peaks(words: list[Word], cfg: VoiceCfg) -> list[Peak]:
    tokens: list[str] = []
    starts: list[float] = []
    for w in words:                     # « clipe-moi », « quelqu'un » : un mot de la transcription, plusieurs morceaux
        for tok in TOKEN.findall(w["w"].lower()):
            tokens.append(tok)
            starts.append(w["s"])
    peaks = []
    for i, tok in enumerate(tokens):
        if not is_clip_request(tokens, i):
            continue
        nxt = tokens[i + 1] if i + 1 < len(tokens) and tokens[i + 1] in OBJECT_AFTER else ""
        start = max(0.0, starts[i] - cfg.lookback_s)
        peaks.append(Peak(start, 1.0, VOICE, f"« {tok}{' ' + nxt if nxt else ''} »", span=starts[i] - start))
    return sorted(peaks, key=lambda p: p.t)
