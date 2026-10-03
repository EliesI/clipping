"""Forme normalisée des liens de vidéos (une même vidéo = une seule adresse)."""
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit, urlunsplit


def normalize_url(url: str) -> str:
    """Une même vidéo YouTube a une seule forme ; ailleurs, on retire fragments et paramètres de suivi."""
    u = urlsplit(url.strip())
    host = u.netloc.lower().removeprefix("www.").removeprefix("m.")
    vid = None
    if host == "youtu.be":
        vid = u.path.lstrip("/").split("/")[0]
    elif host == "youtube.com":
        if u.path == "/watch":
            vid = parse_qs(u.query).get("v", [None])[0]
        elif u.path.startswith(("/shorts/", "/live/", "/embed/")):
            vid = u.path.split("/")[2]
    if vid:
        return f"https://www.youtube.com/watch?v={vid}"
    query = urlencode([(k, v) for k, v in parse_qsl(u.query) if not k.startswith("utm_")])
    return urlunsplit(((u.scheme or "https").lower(), u.netloc.lower(), u.path, query, ""))
