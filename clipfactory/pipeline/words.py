"""Mots horodatés de la transcription."""
import json
from pathlib import Path
from typing import TypedDict


class Word(TypedDict):
    w: str   # texte tel que produit par Whisper (espace initial = nouveau mot)
    s: float
    e: float
    p: float


def merge_fragments(words: list[Word], max_gap: float = 0.3) -> list[Word]:
    """Recolle les morceaux sans espace initial (« l » + « 'IA », « pose » + « -moi »)."""
    out: list[Word] = []
    for w in words:
        if out and not w["w"].startswith(" ") and w["s"] - out[-1]["e"] < max_gap:
            out[-1] = Word(w=out[-1]["w"] + w["w"], s=out[-1]["s"], e=w["e"], p=min(out[-1]["p"], w["p"]))
        else:
            out.append(Word(**w))
    return out


def words_between(words: list[Word], start: float, end: float) -> list[Word]:
    """Mots dont le milieu tombe dans [start, end] : refine peut rogner quelques ms d'un mot de bord."""
    return [w for w in words if start - 1e-6 <= (w["s"] + w["e"]) / 2 <= end + 1e-6]


def load_transcript(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))
