"""Rediffs Twitch réservées aux abonnés, pour l'agent du compte Clipy.fr seulement : cookies d'un compte Twitch abonné
au streamer (CF_TWITCH_COOKIES_B64, fichier cookies.txt en base64, posé par scripts/twitch-cookies.sh). Jamais pour
les vidéos des clients : chaque appel dit s'il y a droit (`allowed`, vidéo de l'agent). Les cookies ne passent jamais
dans les entrées d'une tâche : le PC lit les siens dans .env.gpu ; la tâche n'y joint que le droit (`use`)."""
import base64
import os
import tempfile
from urllib.parse import urlsplit

from clipfactory.settings import get_settings

_active = False                     # tâche en cours sur ce worker : vidéo de l'agent (use)
_cookie_files: dict[str, str] = {}  # contenu base64 → fichier temporaire (yt-dlp le met à jour au fil des appels)


def is_twitch(url: str | None) -> bool:
    host = urlsplit(url or "").netloc.lower().split(":")[0]
    return host == "twitch.tv" or host.endswith(".twitch.tv")


def use(allowed: bool) -> None:
    """Droit aux cookies pour la tâche en cours sur ce worker (remis à False dans un finally)."""
    global _active
    _active = bool(allowed)


def active() -> bool:
    return _active


def _cookie_file(b64: str) -> str:
    path = _cookie_files.get(b64)
    if path is None or not os.path.exists(path):
        fd, path = tempfile.mkstemp(prefix="twitch-cookies-", suffix=".txt")
        with os.fdopen(fd, "wb") as f:
            f.write(base64.b64decode(b64))
        _cookie_files[b64] = path
    return path


def ydl_opts(url: str | None, *, allowed: bool) -> dict:
    """Options yt-dlp (cookies) pour un lien Twitch d'une vidéo de l'agent ; rien sinon."""
    cookies = get_settings().twitch_cookies_b64
    if not (allowed and cookies and is_twitch(url)):
        return {}
    return {"cookiefile": _cookie_file(cookies)}
