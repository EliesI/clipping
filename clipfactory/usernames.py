"""Pseudo (@username) et nom affiché : règles de validité et déduction d'un pseudo libre (fonctions pures)."""
import re
import unicodedata
from typing import Callable

USERNAME_MIN = 3
USERNAME_MAX = 24
DISPLAY_NAME_MAX = 50
FORMAT = re.compile(r"^[a-z0-9](?:[a-z0-9_]*[a-z0-9])?$")
RESERVED = frozenset({
    "admin", "administrator", "root", "support", "help", "api", "app", "www", "mail", "staff", "moderator", "mod",
    "system", "null", "undefined", "me", "settings", "login", "signup", "connexion", "inscription", "clipfactory", "clipy",
})


def normalize_username(username: str) -> str:
    # non ASCII laissé tel quel (donc refusé) : `.lower()` transformerait par ex. le « K » Kelvin en `k`
    return username.lower() if username.isascii() else username


def username_problem(username: str) -> str | None:
    """None si le pseudo (déjà en minuscules) est utilisable, sinon "invalid" ou "reserved"."""
    if not (USERNAME_MIN <= len(username) <= USERNAME_MAX) or not FORMAT.fullmatch(username) or "__" in username:
        return "invalid"
    if username in RESERVED:
        return "reserved"
    return None


def clean_display_name(name: str | None) -> str | None:
    """Nom affiché nettoyé ; None si vide. ValueError si trop long ou avec des caractères de contrôle."""
    if name is None:
        return None
    name = name.strip()
    if not name:
        return None
    if len(name) > DISPLAY_NAME_MAX or any(unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp") for c in name):
        raise ValueError("nom affiché invalide")
    return name


def _slug(base: str) -> str:
    text = unicodedata.normalize("NFKD", base)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"[^a-z0-9_]", "_", text)
    return re.sub(r"_+", "_", text).strip("_")


def suggest_username(base: str, taken: Callable[[str], bool]) -> str:
    """Pseudo valide, libre et non réservé déduit de `base` (pseudo du fournisseur, partie locale d'e-mail…)."""
    slug = _slug(base)
    if len(slug) < USERNAME_MIN:
        slug = f"user_{slug}".strip("_")
    slug = slug[:USERNAME_MAX].strip("_")
    n = 1
    while True:
        suffix = "" if n == 1 else str(n)
        cand = slug[:USERNAME_MAX - len(suffix)].rstrip("_") + suffix
        if username_problem(cand) is None and not taken(cand):
            return cand
        n += 1


def usable_base(base: str | None) -> bool:
    """Vrai si `base` (nom d'un fournisseur…) donne assez de lettres ou chiffres pour en déduire un pseudo."""
    return bool(base) and len(_slug(base)) >= USERNAME_MIN
