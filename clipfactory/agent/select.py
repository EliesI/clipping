"""Tranches d'analyse d'une rediffusion et choix des moments à clipper."""
from collections.abc import Iterable

MIN_CHUNK_S = 600       # reste plus court après une tranche : rattaché à elle (jamais de tranche de moins de 10 min)


def chunk(cursor: float, span_end: float, chunk_s: float) -> tuple[float, float]:
    """Tranche suivante de la rediffusion : [cursor, cursor + chunk_s], bornée à la fin du passage du jeu. Un reste
    de moins de `MIN_CHUNK_S` après elle y est rattaché : jamais de tranche trop courte pour une pré-analyse."""
    end = min(cursor + chunk_s, span_end)
    if span_end - end < MIN_CHUNK_S:
        end = span_end
    return cursor, end


def next_cursor(chunk_end: float, span_end: float, overlap_s: float) -> float:
    """Curseur après une tranche finie : `overlap_s` avant sa fin (un moment à cheval sur la coupe est repris par la
    tranche suivante), ou la fin du passage du jeu (rediffusion finie)."""
    return span_end if chunk_end >= span_end else chunk_end - overlap_s


def _chevauchement(a, b) -> float:
    """Part de chevauchement par rapport au plus court des deux moments."""
    inter = min(a.end_s, b.end_s) - max(a.start_s, b.start_s)
    court = min(a.end_s - a.start_s, b.end_s - b.start_s)
    return inter / court if court > 0 and inter > 0 else 0.0


def pick_moments(proposals: list, span: tuple[float, float], taken: Iterable = ()) -> list[int]:
    """Ids de toutes les propositions dont le milieu tombe dans `span`, meilleurs scores d'abord, sans chevauchement de
    plus de 50 % entre elles ni avec `taken` (moments déjà choisis dans les tranches voisines). Aucun seuil de score."""
    debut, fin = span
    dans = [p for p in proposals if debut <= (p.start_s + p.end_s) / 2 <= fin]
    deja, choisis = list(taken), []
    for p in sorted(dans, key=lambda p: p.score, reverse=True):
        if all(_chevauchement(p, q) <= 0.5 for q in (*deja, *choisis)):
            choisis.append(p)
    return [p.id for p in choisis]
