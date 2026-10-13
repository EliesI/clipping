"""Client de l'API TikTok (Login Kit v2 et Content Posting API) : autorisation, jetons, profil, informations du
créateur, publication d'une vidéo par envoi du fichier (FILE_UPLOAD) et état de la publication.

Les messages des exceptions ne contiennent jamais de jeton ni de code : ils peuvent être journalisés et montrés."""
import base64
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx

AUTH_URL = "https://www.tiktok.com/v2/auth/authorize/"
API = "https://open.tiktokapis.com"
SCOPES = ("user.info.basic", "video.upload", "video.publish")
CALLBACK_PATH = "/backend/tiktok/callback"     # adresse de retour vue par le navigateur (relais /backend)
COOKIE = "cf_tiktok"
COOKIE_PATH = "/backend/tiktok"
HTTP_TIMEOUT_S = 20
UPLOAD_TIMEOUT_S = 300
MB = 1024 * 1024
SINGLE_MAX = 64 * MB          # un seul morceau jusqu'à 64 Mo
CHUNK = 10 * MB               # sinon morceaux de 10 Mo, le dernier absorbe le reste (≤ 128 Mo)
PRIVACY = ("PUBLIC_TO_EVERYONE", "MUTUAL_FOLLOW_FRIENDS", "FOLLOWER_OF_CREATOR", "SELF_ONLY")
CAPTION_MAX = 2200


class TikTokError(Exception):
    """Refus ou panne de TikTok. `retry` : nouvel essai utile (réseau, 5xx, limite de débit) ; `auth` : jeton refusé."""

    def __init__(self, message: str, *, retry: bool = False, auth: bool = False, code: str | None = None):
        super().__init__(message)
        self.retry, self.auth, self.code = retry, auth, code


@dataclass(frozen=True)
class Tokens:
    access_token: str
    refresh_token: str
    open_id: str
    expires_in: int
    refresh_expires_in: int
    scope: str


@dataclass(frozen=True)
class Profile:
    open_id: str
    display_name: str
    avatar_url: str | None


@dataclass(frozen=True)
class Creator:
    nickname: str
    username: str
    avatar_url: str | None
    privacy_options: list[str]
    comment_disabled: bool
    duet_disabled: bool
    stitch_disabled: bool
    max_duration_s: int

    def as_dict(self) -> dict[str, Any]:
        return {"nickname": self.nickname, "username": self.username, "privacy_options": self.privacy_options,
                "comment_disabled": self.comment_disabled, "duet_disabled": self.duet_disabled,
                "stitch_disabled": self.stitch_disabled, "max_duration_s": self.max_duration_s}


def authorization_url(client_key: str, redirect_uri: str, state: str) -> str:
    return AUTH_URL + "?" + urlencode({"client_key": client_key, "scope": ",".join(SCOPES), "response_type": "code",
                                       "redirect_uri": redirect_uri, "state": state})


def _json(r: httpx.Response, what: str) -> dict:
    try:
        body = r.json()
    except ValueError:
        body = {}
    err = body.get("error") if isinstance(body, dict) else None
    # API : enveloppe {"error": {"code": …}} ; jetons : {"error": "invalid_grant", …} à plat
    code = err.get("code") if isinstance(err, dict) else err if isinstance(err, str) and err else None
    if r.status_code == 200 and code in (None, "ok"):
        return body
    retry = r.status_code >= 500 or r.status_code == 429 or code == "rate_limit_exceeded"
    auth = r.status_code == 401 or code in ("access_token_invalid", "scope_not_authorized", "invalid_grant")
    code = code[:64] if isinstance(code, str) else None
    raise TikTokError(f"{what} refusé (HTTP {r.status_code}, {code or 'sans code'})", retry=retry, auth=auth,
                      code=code)


def _call(method: str, url: str, what: str, **kw) -> dict:
    try:
        r = httpx.request(method, url, timeout=HTTP_TIMEOUT_S, **kw)
    except httpx.HTTPError as e:
        raise TikTokError(f"{what} : réseau ({type(e).__name__})", retry=True) from None
    return _json(r, what)


def _tokens(body: dict) -> Tokens:
    try:
        return Tokens(access_token=body["access_token"], refresh_token=body["refresh_token"], open_id=body["open_id"],
                      expires_in=int(body["expires_in"]), refresh_expires_in=int(body["refresh_expires_in"]),
                      scope=str(body.get("scope", "")))
    except (KeyError, TypeError, ValueError):
        raise TikTokError("jetons : réponse incomplète") from None


def _form(data: dict) -> dict:
    return {"data": data, "headers": {"Content-Type": "application/x-www-form-urlencoded",
                                      "Cache-Control": "no-cache"}}


def exchange_code(code: str, client_key: str, client_secret: str, redirect_uri: str) -> Tokens:
    return _tokens(_call("POST", f"{API}/v2/oauth/token/", "échange du code", **_form({
        "client_key": client_key, "client_secret": client_secret, "code": code, "grant_type": "authorization_code",
        "redirect_uri": redirect_uri})))


def refresh(refresh_token: str, client_key: str, client_secret: str) -> Tokens:
    return _tokens(_call("POST", f"{API}/v2/oauth/token/", "renouvellement du jeton", **_form({
        "client_key": client_key, "client_secret": client_secret, "grant_type": "refresh_token",
        "refresh_token": refresh_token})))


def revoke(access_token: str, client_key: str, client_secret: str) -> None:
    _call("POST", f"{API}/v2/oauth/revoke/", "révocation", **_form({
        "client_key": client_key, "client_secret": client_secret, "token": access_token}))


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}


def profile(access_token: str) -> Profile:
    body = _call("GET", f"{API}/v2/user/info/?fields=open_id,avatar_url,display_name", "profil",
                 headers=_bearer(access_token))
    user = (body.get("data") or {}).get("user") or {}
    if not user.get("open_id"):
        raise TikTokError("profil : réponse incomplète")
    return Profile(open_id=user["open_id"], display_name=str(user.get("display_name") or "")[:100],
                   avatar_url=user.get("avatar_url") or None)


def creator_info(access_token: str, *, private_only: bool = False) -> Creator:
    """`private_only` : app pas encore auditée, TikTok n'accepte que « Moi uniquement » (unaudited_client_…)."""
    body = _call("POST", f"{API}/v2/post/publish/creator_info/query/", "informations du créateur",
                 headers=_bearer(access_token), json={})
    d = body.get("data") or {}
    return Creator(nickname=str(d.get("creator_nickname") or ""), username=str(d.get("creator_username") or ""),
                   avatar_url=d.get("creator_avatar_url") or None,
                   privacy_options=[p for p in d.get("privacy_level_options") or []
                                    if p in PRIVACY and (p == "SELF_ONLY" or not private_only)],
                   comment_disabled=bool(d.get("comment_disabled")), duet_disabled=bool(d.get("duet_disabled")),
                   stitch_disabled=bool(d.get("stitch_disabled")),
                   max_duration_s=int(d.get("max_video_post_duration_sec") or 0))


def chunks(size: int) -> tuple[int, int]:
    """(taille de morceau, nombre de morceaux) pour TikTok : un seul jusqu'à 64 Mo ; au-delà, morceaux de 10 Mo, le
    reste absorbé par le dernier (nombre = taille // morceau)."""
    if size <= 0:
        raise ValueError("fichier vide")
    if size <= SINGLE_MAX:
        return size, 1
    return CHUNK, size // CHUNK


def ranges(size: int) -> list[tuple[int, int]]:
    """Plages [début, fin] (incluses) de chaque morceau."""
    chunk, count = chunks(size)
    out = [(i * chunk, (i + 1) * chunk - 1) for i in range(count)]
    out[-1] = (out[-1][0], size - 1)
    return out


def init_upload(access_token: str, size: int, *, post_info: dict | None) -> tuple[str, str]:
    """Publication directe (`post_info`) ou envoi en brouillon (`post_info` None) : (publish_id, upload_url)."""
    chunk, count = chunks(size)
    source = {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk, "total_chunk_count": count}
    if post_info is None:
        url, body = f"{API}/v2/post/publish/inbox/video/init/", {"source_info": source}
    else:
        url, body = f"{API}/v2/post/publish/video/init/", {"post_info": post_info, "source_info": source}
    d = _call("POST", url, "début de la publication", headers=_bearer(access_token), json=body).get("data") or {}
    if not d.get("publish_id") or not d.get("upload_url"):
        raise TikTokError("début de la publication : réponse incomplète")
    return d["publish_id"], d["upload_url"]


def upload(upload_url: str, path: Path) -> None:
    """Envoi du fichier, morceau par morceau, dans l'ordre."""
    size = path.stat().st_size
    with path.open("rb") as f:
        for first, last in ranges(size):
            f.seek(first)
            data = f.read(last - first + 1)
            try:
                r = httpx.put(upload_url, content=data, timeout=UPLOAD_TIMEOUT_S, headers={
                    "Content-Type": "video/mp4", "Content-Length": str(len(data)),
                    "Content-Range": f"bytes {first}-{last}/{size}"})
            except httpx.HTTPError as e:
                raise TikTokError(f"envoi du fichier : réseau ({type(e).__name__})", retry=True) from None
            if r.status_code not in (200, 201, 206):
                raise TikTokError(f"envoi du fichier refusé (HTTP {r.status_code})", retry=r.status_code >= 500
                                  or r.status_code in (403, 404, 416))


@dataclass(frozen=True)
class Status:
    status: str
    fail_reason: str | None
    post_id: str | None


def status(access_token: str, publish_id: str) -> Status:
    d = _call("POST", f"{API}/v2/post/publish/status/fetch/", "état de la publication",
              headers=_bearer(access_token), json={"publish_id": publish_id}).get("data") or {}
    ids = d.get("publicaly_available_post_id") or []
    return Status(status=str(d.get("status") or ""), fail_reason=d.get("fail_reason") or None,
                  post_id=str(ids[0]) if ids else None)


def fetch_avatar(url: str | None, max_bytes: int = 300_000) -> str | None:
    """Avatar en adresse data: (la politique de sécurité du site n'autorise pas les images de TikTok)."""
    if not url or not url.startswith("https://"):
        return None
    try:
        r = httpx.get(url, timeout=HTTP_TIMEOUT_S, follow_redirects=True)
    except httpx.HTTPError:
        return None
    kind = r.headers.get("content-type", "").split(";")[0].strip()
    if r.status_code != 200 or kind not in ("image/jpeg", "image/png", "image/webp") or len(r.content) > max_bytes:
        return None
    return f"data:{kind};base64,{base64.b64encode(r.content).decode('ascii')}"

