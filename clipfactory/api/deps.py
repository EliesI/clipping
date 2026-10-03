"""Dépendances communes de l'API : session de base, compte connecté, administration, propriété des clips."""
import hmac
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from clipfactory.accounts import COOKIE, user_for_token
from clipfactory.db.models import AppUser, Clip, Video
from clipfactory.settings import get_settings

UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


def get_session() -> Iterator[Session]:
    from clipfactory.db.session import session_factory
    with session_factory()() as s:
        yield s


SessionDep = Annotated[Session, Depends(get_session)]


def is_admin(request: Request) -> bool:
    token = get_settings().admin_token
    given = request.headers.get("x-admin-token", "")
    return bool(token) and hmac.compare_digest(given.encode(), token.encode())


def require_admin(request: Request) -> None:
    """Routes de la ligne de commande : jeton d'administration exigé (une session ne suffit jamais)."""
    if not is_admin(request):
        raise HTTPException(403, "jeton d'administration requis")


def current_user(request: Request, s: Session) -> AppUser:
    user = user_for_token(s, request.cookies.get(COOKIE))
    if user is None:
        raise HTTPException(401, "connexion requise")
    # une requête qui modifie des données doit venir du site lui-même (protection CSRF en plus de SameSite)
    if request.method in UNSAFE and request.headers.get("origin", "") not in get_settings().origins:
        raise HTTPException(403, "origine non autorisée")
    return user


def require_verified(user: AppUser) -> AppUser:
    """Paiement et ajout de vidéo : adresse e-mail confirmée et CGU/CGV acceptées exigées (le tableau de bord reste
    accessible ; le site renvoie vers l'écran des CGU un compte qui ne les a pas acceptées)."""
    if user.email_verified_at is None:
        raise HTTPException(403, {"code": "email_unverified", "message": "Confirme ton adresse e-mail"})
    if user.terms_accepted_at is None:
        raise HTTPException(403, {"code": "terms_required", "message": "Accepte les CGU/CGV"})
    return user


def verified_user(request: Request, s: Session) -> AppUser:
    return require_verified(current_user(request, s))


def owned_video(request: Request, s: Session, video_id: int) -> Video:
    """Vidéo du compte connecté ; 404 si elle est à un autre compte (on ne révèle pas qu'elle existe).
    Le jeton d'administration passe partout."""
    admin = is_admin(request)
    user = None if admin else current_user(request, s)
    video = s.get(Video, video_id)
    if video is None or (not admin and video.owner_id != user.id):
        raise HTTPException(404, "vidéo introuvable")
    return video


def owned_clip(request: Request, s: Session, clip_id: int) -> Clip:
    admin = is_admin(request)
    user = None if admin else current_user(request, s)
    clip = s.get(Clip, clip_id)
    if clip is None or (not admin and clip.video.owner_id != user.id):
        raise HTTPException(404, "clip introuvable")
    return clip
