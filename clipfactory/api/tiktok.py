"""Publication sur TikTok (spec 2026-10-13) : connexion du compte (GET /tiktok/start puis /tiktok/callback, navigation
complète, toujours une redirection vers les paramètres du site), compte relié, informations du créateur pour l'écran
de publication, publications d'un clip (création, annulation, reprogrammation).

Fonction réservée aux comptes autorisés (`clip tiktok acces`) : 404 pour les autres, comme si elle n'existait pas."""
import hmac
import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory import google_oauth, ratelimit, social, tiktok
from clipfactory.api.deps import SessionDep, current_user, owned_clip, require_admin
from clipfactory.api.me import clip_status, current_render
from clipfactory.db.models import AppUser, SocialPost
from clipfactory.settings import get_settings

router = APIRouter()
log = logging.getLogger(__name__)

SETTINGS_PATH = {"fr": "/fr/app/settings", "en": "/en/app/settings"}


def _user(request: Request, s: Session) -> AppUser:
    user = current_user(request, s)
    if not social.can_use(s, user):
        raise HTTPException(404, "Not Found")
    return user


def _redirect_uri() -> str:
    return get_settings().site_url.rstrip("/") + tiktok.CALLBACK_PATH


def _back(locale: str, result: str) -> RedirectResponse:
    st = get_settings()
    loc = locale if locale in SETTINGS_PATH else "fr"
    r = RedirectResponse(f"{st.site_url.rstrip('/')}{SETTINGS_PATH[loc]}?onglet=accounts&tiktok={result}", 302)
    r.headers["Cache-Control"] = "no-store"
    r.delete_cookie(tiktok.COOKIE, path=tiktok.COOKIE_PATH, httponly=True, samesite="lax", secure=st.secure_cookie)
    return r


@router.get("/tiktok/start")
def start(request: Request, s: SessionDep) -> RedirectResponse:
    user = _user(request, s)
    st = get_settings()
    ip = ratelimit.client_ip(request)
    if ratelimit.over(s, "tiktok_start_ip", ip):
        return _back(user.locale, "erreur")
    ratelimit.record(s, "tiktok_start_ip", ip)
    s.commit()
    flight = google_oauth.new_flight("", user.locale)
    r = RedirectResponse(tiktok.authorization_url(st.tiktok_client_key, _redirect_uri(), flight.state), 302)
    r.headers["Cache-Control"] = "no-store"
    r.set_cookie(tiktok.COOKIE, google_oauth.seal(flight, st.tiktok_client_secret), max_age=google_oauth.FLIGHT_TTL,
                 httponly=True, samesite="lax", path=tiktok.COOKIE_PATH, secure=st.secure_cookie)
    return r


@router.get("/tiktok/callback")
def callback(request: Request, s: SessionDep, state: str | None = None, code: str | None = None,
             error: str | None = None) -> RedirectResponse:
    user = _user(request, s)
    st = get_settings()
    flight = google_oauth.unseal(request.cookies.get(tiktok.COOKIE), st.tiktok_client_secret)
    if error is not None:
        return _back(user.locale, "annule")
    if flight is None or not state or not hmac.compare_digest(state.encode(), flight.state.encode()):
        log.info("connexion TikTok : state absent, expiré ou différent")
        return _back(user.locale, "erreur")
    if not code or len(code) > 2048:
        return _back(user.locale, "erreur")
    try:
        tokens = tiktok.exchange_code(code, st.tiktok_client_key, st.tiktok_client_secret, _redirect_uri())
        missing = set(tiktok.SCOPES) - set(tokens.scope.replace(" ", "").split(","))
        if missing:
            log.info("connexion TikTok : autorisations refusées (%s)", ",".join(sorted(missing)))
            return _back(user.locale, "autorisations")
        prof = tiktok.profile(tokens.access_token)
    except tiktok.TikTokError as e:
        log.warning("connexion TikTok refusée : %s", e)
        return _back(user.locale, "erreur")
    social.save_account(s, user, tokens, prof, tiktok.fetch_avatar(prof.avatar_url))
    s.commit()
    log.info("compte %s : TikTok relié", user.id)
    return _back(user.locale, "ok")


@router.get("/tiktok/account")
def account(request: Request, s: SessionDep) -> dict:
    """Fonction disponible pour ce compte, et compte TikTok relié."""
    user = current_user(request, s)
    if not social.can_use(s, user):
        return {"enabled": False, "account": None}
    return {"enabled": True, "direct": get_settings().tiktok_audited,
            "account": social.account_view(social.account_for(s, user.id))}


@router.delete("/tiktok/account")
def disconnect(request: Request, s: SessionDep) -> dict:
    user = _user(request, s)
    acc = social.account_for(s, user.id)
    if acc is not None:
        social.disconnect(s, acc)
        s.commit()
    return {"ok": True}


def _ready_account(s: Session, user: AppUser):
    acc = social.account_for(s, user.id)
    if acc is None:
        raise HTTPException(409, {"code": "no_account", "message": "Connecte d'abord ton compte TikTok"})
    try:
        token = social.fresh_token(s, acc)
    except social.Reconnect:
        s.commit()
        raise HTTPException(409, {"code": "reconnect", "message": "Reconnecte ton compte TikTok"}) from None
    except tiktok.TikTokError:
        raise HTTPException(502, {"code": "tiktok", "message": "TikTok ne répond pas, réessaie"}) from None
    s.commit()
    return acc, token


def _creator(token: str) -> tiktok.Creator:
    try:
        return tiktok.creator_info(token, private_only=not get_settings().tiktok_audited)
    except tiktok.TikTokError as e:
        if e.code == "spam_risk_too_many_posts":
            raise HTTPException(429, {"code": "too_many_posts",
                                      "message": "Ce compte a atteint la limite de publications de TikTok pour aujourd'hui"})
        raise HTTPException(502, {"code": "tiktok", "message": "TikTok ne répond pas, réessaie"}) from None


@router.get("/tiktok/creator")
def creator(request: Request, s: SessionDep) -> dict:
    """Ce que l'écran de publication doit montrer (règles de TikTok) : compte, options de confidentialité permises,
    interactions coupées, durée maximale."""
    user = _user(request, s)
    acc, token = _ready_account(s, user)
    c = _creator(token)
    return {**c.as_dict(), "avatar": acc.avatar, "display_name": acc.display_name}


def _ready_clip(s: Session, request: Request, clip_id: int):
    clip = owned_clip(request, s, clip_id)
    _, row = current_render(s, clip)
    if row is None or clip_status(s, clip) not in ("ready", "to_review"):   # rendu présent, pas en cours ni raté
        raise HTTPException(409, {"code": "not_ready", "message": "Le clip doit être rendu avant d'être publié"})
    return clip, row


class PostIn(BaseModel):
    mode: str = Field(pattern="^(direct|draft)$")
    caption: str = Field("", max_length=4000)
    privacy: str | None = None
    allow_comment: bool = False
    allow_duet: bool = False
    allow_stitch: bool = False
    brand_organic: bool = False
    brand_content: bool = False
    scheduled_at: datetime | None = None


def _refused(e: social.PostRefused) -> HTTPException:
    return HTTPException(422, {"code": e.code, "message": str(e)})


@router.post("/clips/{clip_id}/tiktok")
def publish(clip_id: int, body: PostIn, request: Request, s: SessionDep) -> dict:
    user = _user(request, s)
    if body.mode == "direct" and not get_settings().tiktok_audited:
        # TikTok n'accepte la publication directe qu'après l'audit de l'API (compte privé seulement avant) : brouillon
        raise HTTPException(422, {"code": "direct_unavailable",
                                  "message": "La publication directe arrive bientôt : envoie le clip en brouillon"})
    clip, row = _ready_clip(s, request, clip_id)
    acc, token = _ready_account(s, user)
    try:
        post = social.create_post(s, user, clip, acc, social.PostRequest(**body.model_dump()), _creator(token),
                                  row.duration_s)
    except social.PostRefused as e:
        raise _refused(e) from None
    s.commit()
    log.info("clip %s : publication TikTok %s (%s, %s)", clip.id, post.id, post.mode,
             "programmée" if post.scheduled else "immédiate")
    return social.post_view(post)


@router.get("/clips/{clip_id}/tiktok")
def posts(clip_id: int, request: Request, s: SessionDep) -> dict:
    _user(request, s)
    clip = owned_clip(request, s, clip_id)
    rows = s.scalars(select(SocialPost).where(SocialPost.clip_id == clip.id)
                     .order_by(SocialPost.id.desc()).limit(10)).all()
    return {"posts": [social.post_view(p) for p in rows]}


@router.get("/tiktok/caption/{token}")
def caption(token: str, request: Request, s: SessionDep) -> dict:
    """Description d'un brouillon, pour la copier sur le téléphone (page publique ouverte par QR code)."""
    ratelimit.enforce(s, "caption_link_ip", ratelimit.client_ip(request))
    post = social.post_for_caption(s, token[:80])
    if post is None:
        raise HTTPException(404, {"code": "not_found", "message": "Lien expiré ou invalide"})
    return {"caption": post.caption}


def _own_post(s: Session, user: AppUser, post_id: int) -> SocialPost:
    post = s.get(SocialPost, post_id, with_for_update=True)
    if post is None or post.user_id != user.id:
        raise HTTPException(404, "publication introuvable")
    return post


@router.post("/tiktok/posts/{post_id}/cancel")
def cancel(post_id: int, request: Request, s: SessionDep) -> dict:
    user = _user(request, s)
    post = _own_post(s, user, post_id)
    try:
        social.cancel(post)
    except social.PostRefused as e:
        raise _refused(e) from None
    s.commit()
    return social.post_view(post)


class RescheduleIn(BaseModel):
    scheduled_at: datetime


@router.patch("/tiktok/posts/{post_id}")
def reschedule(post_id: int, body: RescheduleIn, request: Request, s: SessionDep) -> dict:
    user = _user(request, s)
    post = _own_post(s, user, post_id)
    try:
        social.reschedule(post, body.scheduled_at)
    except social.PostRefused as e:
        raise _refused(e) from None
    s.commit()
    return social.post_view(post)


class AccessIn(BaseModel):
    value: str = Field(pattern=r"^(all|[0-9,]*)$", max_length=2000)


@router.get("/admin/tiktok/access", dependencies=[Depends(require_admin)])
def get_access(s: SessionDep) -> dict:
    return {"value": social.get_access(s)}


@router.put("/admin/tiktok/access", dependencies=[Depends(require_admin)])
def put_access(body: AccessIn, s: SessionDep) -> dict:
    """Comptes autorisés (`clip tiktok acces`, tests de bout en bout) : identifiants séparés par des virgules ou `all`."""
    social.set_access(s, body.value)
    s.commit()
    return {"value": body.value}
