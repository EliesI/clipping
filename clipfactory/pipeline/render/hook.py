"""Accroche en cascade (modèle minimal) : les mots de la première phrase s'accumulent en escalier, chacun sur
sa ligne ; les petits mots sont plus petits ; le mot-clé (choisi par le cerveau) change de police en boucle."""
import random
import re
import unicodedata

from clipfactory.config import Hook
from clipfactory.pipeline.render.fonts import text_width

END_OF_SENTENCE = re.compile(r"[.?!,;:…]$")


def _norm(word: str) -> str:
    decomposed = unicodedata.normalize("NFKD", word.lower())
    return re.sub(r"[\W_]", "", "".join(c for c in decomposed if not unicodedata.combining(c)))


def is_small(text: str) -> bool:
    return len(_norm(text)) <= 3


def hook_span(words: list[dict], t0: float, hk: Hook, first_cut: float | None) -> int:
    """Nombre de mots de l'accroche : première phrase (prolongée si elle a moins de `min_words` mots, comme
    « Numéro 1. »), bornée en mots, en durée et par la première coupe de plan. 0 si trop courte."""
    n = 0
    for w in words:
        if n >= hk.max_words or w["e"] - t0 > hk.max_s or (first_cut is not None and w["s"] - t0 >= first_cut):
            break
        n += 1
        if END_OF_SENTENCE.search(w["w"].strip()) and n >= hk.min_words:  # phrase trop courte : on continue
            break
    return n if n >= hk.min_words else 0


def keyword_index(texts: list[str], keyword: str | None) -> int:
    """Mot choisi par le cerveau s'il est dans l'accroche, sinon le plus long des mots qui ne sont pas petits."""
    if keyword:
        for i, t in enumerate(texts):
            if _norm(t) == _norm(keyword):
                return i
    return max(range(len(texts)), key=lambda i: (not is_small(texts[i]), len(_norm(texts[i]))))


def layout(texts: list[str], kidx: int, hk: Hook, font: str, spacing: float,
           zone: tuple[int, int, int, int]) -> list[tuple[int, int, int]]:
    """(x, y, taille) de chaque mot, coin haut-gauche : escalier vers la droite, retour vers la gauche au bord ;
    tout est réduit si le bloc dépasse la zone en hauteur."""
    x0, y0, x1, y1 = zone
    scale = 1.0
    for _ in range(4):
        out, x, y, direction, prev = [], x0, y0, 1, None
        for i, t in enumerate(texts):
            ratio = hk.keyword_ratio if i == kidx else hk.small_ratio if is_small(t) else 1.0
            size = max(12, int(hk.size * ratio * scale))
            width = text_width(t, font, size) + spacing * (len(t) - 1)
            if prev is not None:
                px, py, psize, pwidth = prev
                y = py + int(psize * hk.leading)
                x = px + int(hk.step * pwidth) if direction > 0 else px - int(0.25 * width)
                if direction > 0 and x + width > x1:
                    direction = -1
                    x = px - int(0.25 * width)
            x = int(min(max(x, x0), max(x0, x1 - width)))
            out.append((x, y, size))
            prev = (x, y, size, width)
        bottom = y + prev[2]
        if bottom <= y1:
            return out
        scale *= (y1 - y0) / (bottom - y0)
    return out


def glitch_switches(start: float, end: float, lo: float, hi: float, seed: int) -> list[float]:
    """Instants des changements de police du mot-clé : le premier à son apparition, puis à intervalles irréguliers
    tirés entre `lo` et `hi` (déterministes pour un même clip : le son et l'image tombent ensemble)."""
    rng = random.Random(seed)
    out, t = [round(start, 3)], start
    while True:
        t += rng.uniform(lo, hi)
        if t >= end:
            return out
        out.append(round(t, 3))


def parse_font(spec: str) -> tuple[str, bool, bool]:
    """« Famille:bi » → (famille, gras, italique) ; sans suffixe : graisse et style normaux."""
    family, _, flags = spec.partition(":")
    return family.strip(), "b" in flags, "i" in flags


def font_query(spec: str) -> str:
    """Requête fontconfig pour mesurer la police telle que libass la choisira."""
    family, bold, italic = parse_font(spec)
    return family + (":bold" if bold else "") + (":italic" if italic else "")


def font_sequence(n: int, n_fonts: int, seed: int) -> list[int]:
    """Indice de police pour chacun des `n` changements : 0 (police du modèle) au premier, puis au hasard parmi
    toutes, jamais deux fois la même de suite."""
    rng = random.Random(seed)
    seq = [0]
    while len(seq) < n:
        seq.append(rng.choice([k for k in range(n_fonts) if k != seq[-1]]) if n_fonts > 1 else 0)
    return seq[:n]
