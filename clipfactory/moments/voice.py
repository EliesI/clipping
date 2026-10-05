"""Signal « clippez ça » : le streamer **demande** un clip (« clippez », « clip ça », « faut clipper », « mets ça en
clip », « CLIP ! », « clip clip »…) ; le moment visé est dans la minute qui précède (le pic couvre ces 60 s).

On détecte une intention, pas un mot : « les clips TikTok », « va voir le clip », « ton clip d'hier » (le mot
employé comme nom) ne comptent pas — sinon ce signal, le plus lourd de la note, remonte des moments où personne ne
demande rien. Un « clip » seul compte quand il est crié : répété, suivi d'une ponctuation forte ou d'une pause."""
import re

from clipfactory.moments.config import VoiceCfg
from clipfactory.moments.peaks import VOICE, Peak
from clipfactory.pipeline.words import Word

TOKEN = re.compile(r"\w+")
CLIP_FORMS = {"clip", "clips", "clippe", "clipe", "clipper", "cliper", "clippez", "clipez"}
SHOUTED = {"clip", "clippe", "clipe"}                   # formes qui, criées seules, sont une demande
IMPERATIVE = {"clippez", "clipez"}                      # adressé au chat : toujours une demande
# demande dans les 3 mots qui précèdent : « faut clipper », « vous pouvez clipper », « allez clippez »
REQUEST_BEFORE = {"faut", "faudrait", "pouvez", "peux", "allez", "va", "vas"}
# « faites un clip », « il faut le clip » : création d'un clip, malgré le déterminant
CREATE_BEFORE = {"faites", "fais", "faire", "faut", "faudrait"}
PUT_BEFORE = {"mets", "mettez", "met", "mettre"}        # « mets ça en clip »
# complément juste après (« clip ça », « clippe ce moment », « clip it ») : verbe à l'impératif
OBJECT_AFTER = {"ça", "ca", "ce", "le", "la", "les", "moi", "that", "it", "this"}
# déterminant juste avant : le mot est un nom (« les clips », « ton clip », « va voir le clip »)
DETERMINER = {"les", "des", "mes", "tes", "ses", "nos", "vos", "un", "une", "le", "la", "ce", "cet", "ces", "du",
              "mon", "ton", "son", "leur", "leurs", "au", "aux"}
STRONG = re.compile(r"[!.?…]\s*$")
PAUSE_S = 0.5


def is_clip_request(tokens: list[str], i: int, shouted: bool = False) -> bool:
    """`tokens[i]` (en minuscules) est-il une demande de clip, d'après ses voisins ? `shouted` : le mot est suivi
    d'une ponctuation forte, d'une pause ou termine la phrase."""
    t = tokens[i]
    if t not in CLIP_FORMS:
        return False
    if t in IMPERATIVE:
        return True
    before, after = tokens[max(0, i - 3):i], tokens[i + 1:i + 2]
    prev = before[-1] if before else ""
    if before[-2:] == ["quelqu", "un"]:                 # « quelqu'un clip »
        return True
    if prev == "en":                                    # « mets ça en clip »
        return any(b in PUT_BEFORE for b in before)
    if prev in DETERMINER:                              # nom, sauf « faites un clip », « il faut le clip »
        return any(b in CREATE_BEFORE for b in before)
    if t != "clips" and any(b in REQUEST_BEFORE for b in before):
        return True
    if t != "clips" and after and after[0] in OBJECT_AFTER:
        return True
    # crié seul : répété (« clip clip ») ou suivi d'une ponctuation forte, d'une pause, de la fin
    repeated = prev in SHOUTED or (after and after[0] in SHOUTED)
    return t in SHOUTED and (repeated or shouted)


def voice_peaks(words: list[Word], cfg: VoiceCfg) -> list[Peak]:
    tokens: list[str] = []
    starts: list[float] = []
    shouted: list[bool] = []
    for j, w in enumerate(words):          # « clipe-moi », « quelqu'un » : un mot de la transcription, plusieurs morceaux
        toks = TOKEN.findall(w["w"].lower())
        nxt = words[j + 1] if j + 1 < len(words) else None
        strong = bool(STRONG.search(w["w"])) or nxt is None or nxt["s"] - w["e"] > PAUSE_S \
            or (nxt is not None and not TOKEN.search(nxt["w"]) and bool(STRONG.search(nxt["w"])))
        for k, tok in enumerate(toks):
            tokens.append(tok)
            starts.append(w["s"])
            shouted.append(strong and k == len(toks) - 1)
    peaks = []
    for i, tok in enumerate(tokens):
        if not is_clip_request(tokens, i, shouted[i]):
            continue
        nxt = tokens[i + 1] if i + 1 < len(tokens) and tokens[i + 1] in OBJECT_AFTER else ""
        start = max(0.0, starts[i] - cfg.lookback_s)
        peaks.append(Peak(start, 1.0, VOICE, f"« {tok}{' ' + nxt if nxt else ''} »", span=starts[i] - start))
    return sorted(peaks, key=lambda p: p.t)
