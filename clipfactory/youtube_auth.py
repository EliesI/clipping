"""Accès à YouTube depuis un centre de données (VPS, RunPod) : YouTube y répond « confirmez que vous n'êtes pas un
robot ». Les cookies d'un compte Google dédié (CF_YOUTUBE_COOKIES_B64, fichier cookies.txt en base64) et un proxy
(CF_YOUTUBE_PROXY) font passer les téléchargements ; sans cookies, YouTube reste réservé au PC. Les machines RunPod
reçoivent les mêmes réglages dans les entrées de la tâche (`for_inputs`, `use`).

Sans proxy (abonnement résilié le 2026-11-25), ces réglages restent vides : l'agent se passe d'eux (liste à plat de
la chaîne et API officielle depuis le VPS, téléchargements sur son PC) et les liens YouTube des clients sont refusés
(`CF_YOUTUBE_PUBLIC`, api/videos.py).

Quand YouTube bloque malgré tout (cookies expirés, proxy repéré), l'administrateur est prévenu : à chaque tâche en
échec pour ce motif (queue.fail) et par un essai régulier depuis le worker-io (`check`)."""
import base64
import logging
import os
import tempfile

from clipfactory.settings import get_settings
from clipfactory.urls import youtube_id

log = logging.getLogger("clipfactory.youtube")
# vidéo publique stable pour l'essai régulier (« Me at the zoo », première vidéo de YouTube)
CHECK_URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
_BLOCKED = ("not a bot", "cookies are no longer valid", "cookies have been rotated",
            "http error 429", "proxyerror", "unable to connect to proxy", "tunnel connection failed")
FIX = ("Réexporter les cookies du compte Google dédié (navigation privée, extension « Get cookies.txt LOCALLY ») "
       "dans secrets/yt-cookies.txt, puis lancer ./scripts/youtube-cookies.sh depuis le PC. Si le proxy est en "
       "cause : vérifier l'abonnement IPRoyal.")

_override: dict | None = None      # réglages reçus dans les entrées d'une tâche (machine RunPod)
_cookie_files: dict[str, str] = {}  # contenu base64 → fichier temporaire (yt-dlp le met à jour au fil des appels)


def _conf() -> tuple[str, str]:
    if _override is not None:
        return _override.get("proxy", ""), _override.get("cookies_b64", "")
    st = get_settings()
    return st.youtube_proxy, st.youtube_cookies_b64


def enabled() -> bool:
    """YouTube téléchargeable sans le PC : des cookies sont configurés."""
    return bool(_conf()[1])


def for_inputs(url: str | None) -> dict | None:
    """Réglages à joindre aux entrées d'une tâche GPU distante pour un lien YouTube."""
    proxy, cookies = _conf()
    if not (url and youtube_id(url) and cookies):
        return None
    return {"proxy": proxy, "cookies_b64": cookies}


def use(conf: dict | None) -> None:
    """Applique (ou retire, None) les réglages reçus dans les entrées d'une tâche."""
    global _override
    _override = conf


def _cookie_file(b64: str) -> str:
    path = _cookie_files.get(b64)
    if path is None or not os.path.exists(path):
        fd, path = tempfile.mkstemp(prefix="yt-cookies-", suffix=".txt")
        with os.fdopen(fd, "wb") as f:
            f.write(base64.b64decode(b64))
        _cookie_files[b64] = path
    return path


def ydl_opts(url: str | None) -> dict:
    """Options yt-dlp à ajouter pour un lien YouTube (cookies, proxy) ; rien pour les autres liens."""
    return channel_opts() if url and youtube_id(url) else {}


def channel_opts() -> dict:
    """Options yt-dlp (cookies, proxy) pour lire une page YouTube sans identifiant de vidéo (onglet d'une chaîne)."""
    proxy, cookies = _conf()
    if not cookies:
        return {}
    opts = {"cookiefile": _cookie_file(cookies)}
    if proxy:
        opts["proxy"] = proxy
    return opts


def is_blocked(message: str | None) -> bool:
    m = (message or "").lower()
    return any(p in m for p in _BLOCKED)


def alert(s, error: str) -> bool:
    """Prévient l'administrateur que YouTube bloque (au plus une fois par heure)."""
    from clipfactory.alerts import admin_alert
    return admin_alert(s, "youtube_blocked", f"YouTube bloque les téléchargements.\n\n{FIX}\n\nErreur : {error[:800]}")


def check() -> str | None:
    """Essai réel (lecture des informations d'une vidéo publique) ; renvoie l'erreur, None si YouTube répond."""
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True,
            **ydl_opts(CHECK_URL)}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.extract_info(CHECK_URL, download=False)
    except Exception as e:  # noqa: BLE001 — toute panne compte (proxy, cookies, réseau)
        return str(e).splitlines()[0][:500]
    return None
