"""Mesure du texte telle que libass le rendra : partagée par le rendu (bandeau titre) et le contrôle qualité."""
import re
import struct
import subprocess
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont


FONTS_DIR = Path("/usr/share/fonts")


def safe_font_name(name: str) -> bool:
    """Nom de police acceptable pour fontconfig : jamais lu comme une option (« -… ») ni comme un chemin."""
    return (0 < len(name) <= 100 and not name.startswith("-") and "/" not in name and "\\" not in name
            and name.isprintable())


@lru_cache(maxsize=8)
def font_file(name: str) -> str:
    """Fichier de police comme libass le choisit : nom complet exact (« Nimbus Sans Bold »), sinon famille."""
    if not safe_font_name(name):
        raise ValueError("nom de police invalide")
    exact = subprocess.run(["fc-list", f":fullname={name}", "file"], capture_output=True, text=True, check=True).stdout
    files = sorted(line.rstrip(": \n") for line in exact.splitlines() if line.strip())
    if files:
        return next((f for f in files if f.endswith((".otf", ".ttf"))), files[0])
    return subprocess.run(["fc-match", "-f", "%{file}", "--", name], capture_output=True, text=True, check=True).stdout


@lru_cache(maxsize=8)
def ass_em_scale(path: str) -> float:
    """Taille em rendue par libass pour une taille ASS de 1 : libass donne à usWinAscent + usWinDescent
    (table OS/2) la hauteur demandée, alors que PIL prend la taille comme em."""
    data = Path(path).read_bytes()
    base = struct.unpack(">I", data[12:16])[0] if data[:4] == b"ttcf" else 0  # collection : première police
    tables = {}
    for i in range(struct.unpack(">H", data[base + 4:base + 6])[0]):
        rec = base + 12 + 16 * i
        tables[data[rec:rec + 4]] = struct.unpack(">I", data[rec + 8:rec + 12])[0]
    if b"OS/2" not in tables or b"head" not in tables:
        return 1.0
    upem = struct.unpack(">H", data[tables[b"head"] + 18:tables[b"head"] + 20])[0]
    win = sum(struct.unpack(">HH", data[tables[b"OS/2"] + 74:tables[b"OS/2"] + 78]))
    return upem / win if win else 1.0


@lru_cache(maxsize=16)
def font_charset(path: str) -> tuple[tuple[int, int], ...]:
    """Plages de caractères couvertes par un fichier de police (fontconfig, comme libass)."""
    out = subprocess.run(["fc-query", "--index", "0", "--format", "%{charset}", path], capture_output=True,
                         text=True, check=True).stdout
    ranges = []
    for part in out.split():
        lo, _, hi = part.partition("-")
        ranges.append((int(lo, 16), int(hi or lo, 16)))
    return tuple(ranges)


def drop_missing_glyphs(text: str, font_name: str) -> str:
    """Retire les caractères que la police ne sait pas afficher (émojis : carré vide au rendu), puis les espaces
    en trop laissés par ce retrait. Un texte entièrement couvert est renvoyé tel quel."""
    ranges = font_charset(font_file(font_name))
    kept = "".join(c for c in text if c in "\n\r" or any(lo <= ord(c) <= hi for lo, hi in ranges))
    if kept == text:
        return text
    return re.sub(r" {2,}", " ", re.sub(r" +(?=\\N)|(?<=\\N) +", "", kept)).strip()


@lru_cache(maxsize=4096)
def text_width(text: str, font_name: str, size: float) -> float:
    """Largeur en pixels de sortie d'un texte rendu par libass dans cette police et cette taille ASS."""
    path = font_file(font_name)
    return ImageFont.truetype(path, size * ass_em_scale(path)).getlength(text)
