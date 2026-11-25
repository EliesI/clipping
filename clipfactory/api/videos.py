"""Ajout de vidéo depuis le site : aperçu d'un lien (yt-dlp sans téléchargement), envoi de fichier en parties vers
le stockage, création de la vidéo et réservation du solde (minutes d'analyse ou clip) dans la même transaction.

L'envoi passe par le relais /backend de Next.js, qui garde chaque requête en mémoire (210 Mo au plus) : le fichier
part donc en parties de 16 Mio (envoi S3 en plusieurs parties, toutes de même taille sauf la dernière, comme l'exige
R2). La fiche uploads/<compte>/<id>.json garde le nom, la taille, l'envoi en cours et, une fois complet, la durée.
"""
import json
import logging
import re
import subprocess
import time
import uuid
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
import yt_dlp
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from clipfactory import blobstore, credits, pricing, ratelimit, youtube_auth
from clipfactory.api.deps import SessionDep, current_user, verified_user
from clipfactory.config import profile_config
from clipfactory.db.models import AppUser, Profile, TaskKind, Video, VideoState
from clipfactory.media import INTERNAL_HTTP, probe
from clipfactory.queue import enqueue
from clipfactory.scoring import guess_kind
from clipfactory.storage import UPLOAD_EXTS, UPLOAD_ID_RE, put_json, upload_key, upload_meta_key
from clipfactory.pipeline.ingest import ALLOWED_EXTRACTORS
from clipfactory.settings import get_settings
from clipfactory.urls import normalize_url, youtube_id

log = logging.getLogger(__name__)
router = APIRouter()

PART_SIZE = 16 * 1024 * 1024
MAX_UPLOAD = 4 * 1024 ** 3        # bêta : 4 Go
MIN_RANGE_S = 10
MAX_BUSY = 3                      # vidéos en file ou en traitement par compte (sauf compte sans limite)
DURATION_SLACK_S = 1.0            # durée de yt-dlp arrondie : une fin un peu au-delà est ramenée à la durée
PROBE_TTL_S = 1800
CONTENT_TYPES = {"mp4": "video/mp4", "mov": "video/quicktime", "mkv": "video/x-matroska", "webm": "video/webm"}
_PROBES: dict[tuple[int, str], tuple[float, dict]] = {}


def _err(status: int, code: str, **extra) -> HTTPException:
    return HTTPException(status, {"code": code, **extra})


def guess_profile(url: str) -> str:
    host = urlsplit(url).netloc.lower().split(":")[0]
    return "twitch" if host == "twitch.tv" or host.endswith(".twitch.tv") else "default"


def probe_error_code(message: str) -> str:
    """Code d'erreur d'un lien que yt-dlp n'a pas pu lire : rediff Twitch réservée aux abonnés (à envoyer en fichier),
    vidéo privée, sinon indisponible."""
    m = message.lower()
    if "subscriber-only" in m or "vod_manifest_restricted" in m or "unauthorized_entitlements" in m:
        return "sub_only"
    return "private" if "private" in m else "unavailable"


def probe_url(url: str, *, twitch_auth: bool = False) -> dict:
    """Infos d'un lien sans téléchargement (yt-dlp). `twitch_auth` : agent seulement (rediffs réservées aux
    abonnés), jamais pour un client."""
    from clipfactory import twitch_auth as tw
    opts = {"quiet": True, "no_warnings": True, "skip_download": True, "noplaylist": True,
            "allowed_extractors": ALLOWED_EXTRACTORS,   # pas d'extracteur générique (adresses internes)
            **youtube_auth.ydl_opts(url), **tw.ydl_opts(url, allowed=twitch_auth)}
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=False)


_ISO_DURATION = re.compile(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


def iso_duration_s(value: str | None) -> int:
    """Durée ISO 8601 de l'API YouTube (PT1H2M3S) en secondes ; 0 si absente ou illisible."""
    m = _ISO_DURATION.match(value or "")
    if not m:
        return 0
    d, h, mi, sec = (int(g or 0) for g in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + sec


class YoutubeApiError(Exception):
    """API YouTube injoignable ou en erreur ; le message ne contient jamais l'adresse (elle porte la clé)."""


def youtube_api_items(ids: list[str], key: str) -> list[dict]:
    """Fiches de vidéos YouTube (titre, date, durée, direct) par l'API officielle, 50 au plus par appel."""
    try:
        r = httpx.get("https://www.googleapis.com/youtube/v3/videos", timeout=10,
                      params={"part": "snippet,contentDetails", "id": ",".join(ids), "key": key})
        r.raise_for_status()
        return r.json().get("items") or []
    except (httpx.HTTPError, ValueError) as e:
        status = getattr(getattr(e, "response", None), "status_code", None)
        raise YoutubeApiError(f"API YouTube indisponible ({type(e).__name__}{f', {status}' if status else ''})") from None


def probe_youtube_api(vid: str, key: str) -> dict:
    """Infos d'une vidéo YouTube par l'API officielle ; 422 si introuvable, privée, en direct ou sans durée."""
    try:
        items = youtube_api_items([vid], key)
    except YoutubeApiError as e:
        log.warning("%s", e)
        raise _err(422, "unavailable") from None
    if not items:
        raise _err(422, "unavailable")
    snippet = items[0].get("snippet", {})
    duration = iso_duration_s(items[0].get("contentDetails", {}).get("duration"))
    if duration <= 0 or snippet.get("liveBroadcastContent") in ("live", "upcoming"):
        raise _err(422, "no_duration")
    thumbs = snippet.get("thumbnails", {})
    thumb = next((thumbs[k]["url"] for k in ("maxres", "high", "medium") if k in thumbs), None)
    return {"title": snippet.get("title"), "channel": snippet.get("channelTitle"),
            "duration_s": float(duration), "thumbnail": thumb, "category": snippet.get("categoryId")}


def ingest_kind(url: str | None, agent: bool = False) -> TaskKind:
    """Lien YouTube d'une vidéo de l'agent : téléchargé sur le PC (IP résidentielle ; sans proxy, YouTube bloque le
    VPS). Pour les autres, sur le PC quand le réglage est actif et qu'aucun cookie YouTube n'est configuré ; le reste
    (et YouTube avec cookies) sur worker-io."""
    if url and youtube_id(url) and (agent or (get_settings().youtube_ingest_on_gpu and not youtube_auth.enabled())):
        return TaskKind.INGEST_REMOTE
    return TaskKind.INGEST


def _http_url(raw: str) -> str:
    raw = raw.strip()
    if not raw.lower().startswith(("http://", "https://")) or not urlsplit(raw).netloc:
        raise _err(422, "bad_url")
    return normalize_url(raw)


def _probe(user_id: int, url: str) -> dict:
    """Aperçu d'un lien, gardé 30 min par compte : l'ajout qui suit ne relance pas yt-dlp."""
    hit = _PROBES.get((user_id, url))
    if hit is not None and time.monotonic() - hit[0] < PROBE_TTL_S:
        return hit[1]
    key, vid = get_settings().youtube_api_key, youtube_id(url)
    if key and vid:
        out = {"url": url, **probe_youtube_api(vid, key), "profile": guess_profile(url)}
        out["kind"] = guess_kind(twitch=False, title=out["title"], category=out.pop("category"),
                                 duration_s=out["duration_s"])
        _PROBES[(user_id, url)] = (time.monotonic(), out)
        return out
    try:
        info = probe_url(url)
    except yt_dlp.utils.DownloadError as e:
        raise _err(422, probe_error_code(str(e))) from e
    if info.get("_type") == "playlist" or info.get("entries") is not None:
        raise _err(422, "playlist")
    if not info.get("duration") or info.get("is_live"):
        raise _err(422, "no_duration")
    profile = guess_profile(url)
    category = (info.get("categories") or [None])[0]
    out = {"url": url, "title": info.get("title"), "channel": info.get("channel") or info.get("uploader"),
           "duration_s": float(info["duration"]), "thumbnail": info.get("thumbnail"), "profile": profile,
           "kind": guess_kind(twitch=profile == "twitch", title=info.get("title"),
                              category=category, duration_s=float(info["duration"])),
           # jeu d'une rediff Twitch (sa catégorie) : vérifié dès l'ajout (alerte avant l'analyse)
           "game_category": category if profile == "twitch" else None}
    _PROBES[(user_id, url)] = (time.monotonic(), out)
    return out


YOUTUBE_UNAVAILABLE = "YouTube est indisponible pour le moment : envoie le fichier de la vidéo."


def _refuse_youtube(s: Session, user: AppUser, url: str) -> None:
    """Sans proxy, rien ne télécharge YouTube pour un client (le VPS est bloqué, le PC réservé à l'agent) : lien
    refusé avant tout débit, et le propriétaire est prévenu (Telegram). `CF_YOUTUBE_PUBLIC=1` rétablit YouTube."""
    if get_settings().youtube_public or not youtube_id(url):
        return
    from clipfactory import pilotage
    pilotage.youtube_refused(s, user, url)
    s.commit()                        # envoie la notification (et garde le compteur de limite de débit)
    raise _err(422, "youtube_unavailable", message=YOUTUBE_UNAVAILABLE)


class ProbeIn(BaseModel):
    url: str = Field(min_length=1, max_length=2000)


@router.post("/me/videos/probe")
def probe_link(body: ProbeIn, request: Request, s: SessionDep) -> dict:
    user = verified_user(request, s)
    ratelimit.enforce(s, "probe_user", f"u{user.id}")
    url = _http_url(body.url)
    _refuse_youtube(s, user, url)
    out = _probe(user.id, url)
    prof = s.scalar(select(Profile).where(Profile.name == out["profile"]))
    # au-delà d'un clip : recherche des moments puis écran de choix (le site compare avec la plage choisie)
    return {**out, "max_clip_s": profile_config(s, prof.id).rules.max_duration_s if prof else 90}


@router.get("/me/preanalysis/quote")
def preanalysis_quote(seconds: float, request: Request, s: SessionDep) -> dict:
    """Coût de la recherche des moments pour `seconds` de vidéo : minutes d'analyse débitées et minutes disponibles
    (None : compte sans limite)."""
    user = current_user(request, s)
    monthly, pack = credits.balance(s, user.id, credits.MINUTES)
    return {"minutes": pricing.analysis_minutes(seconds), "clip_credits": pricing.CLIP_CREDITS,
            "left_minutes": None if user.unlimited else monthly + pack,
            # sans assez de minutes : montée directe possible jusqu'à direct_max_s, `direct_clips` clips réservés
            "direct": direct_fallback(s, user, seconds), "direct_max_s": pricing.DIRECT_MAX_S,
            "direct_clips": pricing.direct_clips(seconds)}


@router.get("/me/profiles")
def list_profiles(request: Request, s: SessionDep) -> list[str]:
    current_user(request, s)
    return list(s.scalars(select(Profile.name).order_by(Profile.name)))


# --- envoi de fichier -----------------------------------------------------------------------------------------

class UploadIn(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    size: int = Field(gt=0)


def _own_upload(user_id: int, upload_id: str) -> str:
    if not UPLOAD_ID_RE.match(upload_id):
        raise _err(404, "unknown_upload")
    return upload_key(user_id, upload_id)


def _meta(key: str) -> dict:
    try:
        return json.loads(blobstore.get_bytes(upload_meta_key(key)))
    except blobstore.StorageNotFound:
        raise _err(404, "unknown_upload") from None


def _parts(size: int) -> int:
    return max(1, -(-size // PART_SIZE))


@router.post("/me/uploads", status_code=201)
def start_upload(body: UploadIn, request: Request, s: SessionDep) -> dict:
    user = verified_user(request, s)
    ratelimit.enforce(s, "upload_user", f"u{user.id}")
    ext = Path(body.filename).suffix.lower().lstrip(".")
    if ext not in UPLOAD_EXTS:
        raise _err(415, "bad_format")
    if body.size > MAX_UPLOAD:
        raise _err(413, "too_big")
    upload_id = f"{uuid.uuid4().hex}.{ext}"
    key = upload_key(user.id, upload_id)
    multipart = blobstore.multipart_start(key, CONTENT_TYPES[ext])
    put_json(upload_meta_key(key), json.dumps({"filename": Path(body.filename).name, "size": body.size,
                                               "multipart": multipart, "parts": _parts(body.size),
                                               "duration_s": None}))
    return {"upload_id": upload_id, "part_size": PART_SIZE, "parts": _parts(body.size)}


@router.put("/me/uploads/{upload_id}/parts/{number}", status_code=204)
async def upload_part(upload_id: str, number: int, request: Request, s: SessionDep) -> Response:
    user = current_user(request, s)
    key = _own_upload(user.id, upload_id)
    meta = await run_in_threadpool(_meta, key)
    if meta["duration_s"] is not None:
        raise _err(409, "upload_complete")
    if not 1 <= number <= meta["parts"]:
        raise _err(400, "bad_part")
    expected = PART_SIZE if number < meta["parts"] else meta["size"] - PART_SIZE * (meta["parts"] - 1)
    data = await request.body()
    if len(data) != expected:
        raise _err(400, "bad_part")
    await run_in_threadpool(blobstore.multipart_put, key, meta["multipart"], number, data)
    return Response(status_code=204)


@router.post("/me/uploads/{upload_id}/complete")
def complete_upload(upload_id: str, request: Request, s: SessionDep) -> dict:
    user = current_user(request, s)
    key = _own_upload(user.id, upload_id)
    meta = _meta(key)
    if meta["duration_s"] is None:
        if len(blobstore.multipart_parts(key, meta["multipart"])) != meta["parts"]:
            raise _err(409, "missing_parts")
        blobstore.multipart_complete(key, meta["multipart"])
        try:
            # lien signé interne (http vers le stockage) : formats des envois seulement, aucun autre protocole
            meta["duration_s"] = probe(blobstore.signed_url(key, internal=True), untrusted=INTERNAL_HTTP).duration
        except subprocess.CalledProcessError:
            blobstore.delete(key)
            blobstore.delete(upload_meta_key(key))
            raise _err(415, "unreadable") from None
        put_json(upload_meta_key(key), json.dumps(meta))
    return {"upload_id": upload_id, "filename": meta["filename"], "duration_s": meta["duration_s"]}


# --- ajout ----------------------------------------------------------------------------------------------------

class AddVideoIn(BaseModel):
    url: str | None = Field(None, max_length=2000)
    upload_id: str | None = Field(None, max_length=64)
    profile: str = Field("default", max_length=100)
    start_s: float | None = Field(None, ge=0)
    end_s: float | None = Field(None, gt=0)
    kind: Literal["auto", "gaming", "discussion", "podcast", "vlog"] = "auto"   # type de vidéo (notation) ; auto : deviné

    @model_validator(mode="after")
    def _one_source(self) -> "AddVideoIn":
        self.url = self.url.strip() if self.url and self.url.strip() else None
        if (self.url is None) == (self.upload_id is None):
            raise ValueError("donner soit `url`, soit `upload_id`")
        return self


def _same(column, value):
    return column.is_(None) if value is None else column == value


def _out(v: Video, existing: bool = False) -> dict:
    return {"id": v.id, "state": v.state, "title": v.title, "existing": existing,
            "credits_reserved": v.credits_reserved,
            "mode": "choose" if v.state in (VideoState.PREANALYZING, VideoState.CHOOSING) or v.preanalysis_s is not None
            else "direct"}


@router.post("/me/videos", status_code=201)
def add_video(body: AddVideoIn, request: Request, response: Response, s: SessionDep) -> dict:
    user = verified_user(request, s)
    ratelimit.enforce(s, "video_user", f"u{user.id}")
    ratelimit.enforce(s, "video_ip", ratelimit.client_ip(request))
    profile = s.scalar(select(Profile).where(Profile.name == body.profile))
    if profile is None:
        raise _err(422, "bad_profile")
    url = game_category = None
    if body.url is not None:
        url = _http_url(body.url)
        _refuse_youtube(s, user, url)
        info = _probe(user.id, url)    # yt-dlp (parfois lent) avant de prendre le verrou du solde
        source, duration, title, channel = {"url": url}, info["duration_s"], info["title"], info["channel"]
        guessed, game_category = info.get("kind"), info.get("game_category")
    credits.lock_balance(s, user.id)   # verrou par compte : deux ajouts simultanés passent l'un après l'autre
    if body.upload_id is not None:
        key = _own_upload(user.id, body.upload_id)
        existing = s.scalar(select(Video).where(Video.owner_id == user.id, Video.source_path == key))
        if existing is not None:
            response.status_code = 200
            return _out(existing, existing=True)
        meta = _meta(key)
        if meta["duration_s"] is None:
            raise _err(409, "upload_incomplete")
        source, duration = {"source_path": key}, float(meta["duration_s"])
        title, channel = Path(meta["filename"]).stem, None
        guessed = guess_kind(twitch=False, title=title, duration_s=duration)
    start = body.start_s or 0.0
    if body.end_s is not None and body.end_s > duration + DURATION_SLACK_S:
        raise _err(422, "bad_range")
    end = duration if body.end_s is None else min(body.end_s, duration)
    if start >= end or end - start < MIN_RANGE_S:
        raise _err(422, "bad_range")
    partial = start > 0 or end < duration
    range_start, range_end = (start, end) if partial else (None, None)
    if url is not None:
        # même lien et même plage (ou les deux sans plage) : vidéo existante, sans débit ; autre plage : nouvelle
        # vidéo (plusieurs passages d'une longue rediff)
        existing = s.scalar(select(Video).where(
            Video.owner_id == user.id, Video.url == url, Video.state != VideoState.FAILED,
            _same(Video.range_start_s, range_start), _same(Video.range_end_s, range_end)).order_by(Video.id.desc()))
        if existing is not None:
            response.status_code = 200
            return _out(existing, existing=True)
    if not user.unlimited:
        busy = s.scalar(select(func.count()).select_from(Video).where(
            Video.owner_id == user.id, Video.passage.is_(False),    # les passages choisis ne bloquent pas l'ajout
            Video.state.in_((VideoState.QUEUED, VideoState.PROCESSING, VideoState.PREANALYZING))))
        if busy >= MAX_BUSY:
            raise HTTPException(429, {"code": "too_many", "message": "Attends la fin d'un traitement"})
    try:
        video = create_video(s, user, profile, source=source, title=title, channel=channel, duration=duration,
                             range_start=range_start, range_end=range_end, url=url,
                             kind=guessed if body.kind == "auto" else body.kind)
    except credits.InsufficientCredits as e:
        s.rollback()
        raise _err(402, "insufficient_credits", needed=e.needed, available=e.available, unit=e.unit) from None
    if video.state == VideoState.PREANALYZING and video.kind == "gaming":
        from clipfactory.pipeline.preanalyze import early_game_alert
        early_game_alert(s, video, game_category)
    s.commit()
    return _out(video)


def direct_fallback(s: Session, user: AppUser, seconds: float) -> bool:
    """Vidéo de 10 min au plus sans assez de minutes d'analyse : montée directement plutôt que refusée."""
    if user.unlimited or seconds > pricing.DIRECT_MAX_S:
        return False
    return sum(credits.balance(s, user.id, credits.MINUTES)) < pricing.analysis_minutes(seconds)


def create_video(s: Session, user: AppUser, profile: Profile, *, source: dict, title: str | None,
                 channel: str | None, duration: float, range_start: float | None = None,
                 range_end: float | None = None, url: str | None = None, kind: str | None = None) -> Video:
    """Vidéo, solde réservé (minutes d'analyse d'une vidéo longue, 1 clip d'une vidéo courte) et première tâche (site
    et banc d'essai) ; ne valide pas. Lève `credits.InsufficientCredits` (l'appelant annule la transaction)."""
    start, end = range_start or 0.0, duration if range_end is None else range_end
    # plus long qu'un clip : recherche des moments puis écran de choix ; sinon traité directement. Sans assez de
    # minutes d'analyse, une vidéo de 10 min au plus est aussi montée directement (1 clip par clip obtenu)
    choose = end - start > profile_config(s, profile.id).rules.max_duration_s and not direct_fallback(s, user, end - start)
    if choose:
        cost, unit = pricing.analysis_minutes(end - start), credits.MINUTES
        video = Video(**source, title=title, channel=channel, owner_id=user.id, profile_id=profile.id,
                      range_start_s=range_start, range_end_s=range_end, minutes_reserved=cost,
                      state=VideoState.PREANALYZING, preanalysis_s=int(round(end - start)),
                      duration_s=duration, kind=kind)   # durée d'origine : bornes des passages (jamais téléchargée en vidéo)
    else:
        cost, unit = pricing.direct_clips(end - start), credits.CLIPS
        video = Video(**source, title=title, channel=channel, owner_id=user.id, profile_id=profile.id,
                      range_start_s=range_start, range_end_s=range_end, credits_reserved=cost, kind=kind)
    s.add(video)
    s.flush()
    credits.reserve(s, user, video, cost, unit)
    if choose:
        # YouTube bloque les IP de datacenter : la recherche des moments d'un lien YouTube reste sur le PC
        pc_only = bool(url and youtube_id(url)) and not youtube_auth.enabled()
        enqueue(s, TaskKind.PREANALYZE, video_id=video.id, payload={"pc_only": True} if pc_only else None)
    else:
        enqueue(s, ingest_kind(url), video_id=video.id)
    return video
