"""Publication des clips sur TikTok (spec 2026-10-13) : accès à la fonction, compte relié et ses jetons, création et
annulation des publications, boucle d'envoi du worker-io.

Les publications vivent dans `social_post`, hors de la file `task` : une publication programmée dans trois jours ne
bloque pas les déploiements. La boucle réserve une publication due (bail de 10 min), envoie le fichier à TikTok, puis
lit l'état de la publication jusqu'à son issue. Après un redémarrage, une publication dont le bail a expiré est reprise :
si TikTok connaît déjà sa publication (`publish_id`), son état est relu, sinon elle est renvoyée."""
import hashlib
import hmac
import logging
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from clipfactory import blobstore, mailer, secretbox, site_links, tiktok
from clipfactory.db.models import AppSetting, AppUser, Clip, SocialAccount, SocialPost
from clipfactory.settings import get_settings
from clipfactory.shutdown import STOP

log = logging.getLogger(__name__)

ACCESS_KEY = "tiktok_access"
PLATFORM = "tiktok"
ACTIVE = ("scheduled", "sending", "processing")
FINAL = ("published", "inbox", "failed", "cancelled")
LEASE = timedelta(minutes=10)
MIN_DELAY = timedelta(minutes=5)
CAPTION_LINK_TTL = timedelta(days=14)   # page « copier la description » d'un brouillon
MAX_DELAY = timedelta(days=30)
MAX_ATTEMPTS = 3
RETRY_DELAYS = (timedelta(minutes=1), timedelta(minutes=5))
CHECK_EVERY = timedelta(seconds=15)
PROCESSING_MAX = timedelta(hours=1)
REFRESH_MARGIN = timedelta(minutes=5)
POLL_S = 5.0


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------------------------------------- accès

def get_access(s: Session) -> str:
    """`all`, ou identifiants de comptes séparés par des virgules (vide : personne)."""
    row = s.get(AppSetting, ACCESS_KEY)
    return row.value if row is not None else ""


def set_access(s: Session, value: str) -> None:
    s.execute(insert(AppSetting).values(key=ACCESS_KEY, value=value)
              .on_conflict_do_update(index_elements=["key"], set_={"value": value, "updated_at": func.now()}))


def access_ids(value: str) -> set[int]:
    return {int(p) for p in value.split(",") if p.strip().isdigit()}


def can_use(s: Session, user: AppUser) -> bool:
    if not get_settings().tiktok_enabled:
        return False
    value = get_access(s)
    return value == "all" or user.id in access_ids(value)


# ------------------------------------------------------------------------------------------------- compte relié

def account_for(s: Session, user_id: int) -> SocialAccount | None:
    return s.scalar(select(SocialAccount).where(SocialAccount.user_id == user_id, SocialAccount.platform == PLATFORM))


def save_account(s: Session, user: AppUser, tokens: tiktok.Tokens, profile: tiktok.Profile,
                 avatar: str | None, now: datetime | None = None) -> SocialAccount:
    """Compte TikTok relié (remplace le précédent : un seul compte par réseau pour l'instant)."""
    now = now or utcnow()
    acc = account_for(s, user.id)
    if acc is None:
        acc = SocialAccount(user_id=user.id, platform=PLATFORM)
        s.add(acc)
    elif acc.external_id != profile.open_id:
        # autre compte TikTok : les publications programmées pour l'ancien ne partiront pas vers le nouveau
        for post in s.scalars(select(SocialPost).where(SocialPost.account_id == acc.id,
                                                       SocialPost.state == "scheduled")):
            post.state, post.error = "cancelled", "compte TikTok remplacé"
    acc.external_id = profile.open_id
    acc.display_name = profile.display_name
    acc.avatar = avatar
    _store_tokens(acc, tokens, now)
    s.flush()
    return acc


def _store_tokens(acc: SocialAccount, tokens: tiktok.Tokens, now: datetime) -> None:
    acc.access_token = secretbox.seal(tokens.access_token)
    acc.refresh_token = secretbox.seal(tokens.refresh_token)
    acc.access_expires_at = now + timedelta(seconds=tokens.expires_in)
    acc.refresh_expires_at = now + timedelta(seconds=tokens.refresh_expires_in)
    acc.scopes = tokens.scope
    acc.status = "ok"


class Reconnect(Exception):
    """Jetons refusés ou illisibles : l'utilisateur doit reconnecter son compte TikTok."""


def fresh_token(s: Session, acc: SocialAccount, now: datetime | None = None) -> str:
    """Jeton d'accès valide (renouvelé s'il expire dans moins de 5 min). Le renouvellement est écrit dans la session
    de l'appelant ; refus → compte marqué `reconnect` et Reconnect."""
    now = now or utcnow()
    if acc.status != "ok":
        raise Reconnect("compte TikTok à reconnecter")
    st = get_settings()
    try:
        if acc.access_expires_at - now > REFRESH_MARGIN:
            return secretbox.open_(acc.access_token)
        if acc.refresh_expires_at <= now:
            raise tiktok.TikTokError("jeton de renouvellement expiré", auth=True)
        tokens = tiktok.refresh(secretbox.open_(acc.refresh_token), st.tiktok_client_key, st.tiktok_client_secret)
    except secretbox.SecretError as e:
        acc.status = "reconnect"
        raise Reconnect(str(e)) from None
    except tiktok.TikTokError as e:
        if not e.auth:
            raise
        acc.status = "reconnect"
        raise Reconnect(str(e)) from None
    _store_tokens(acc, tokens, now)
    return tokens.access_token


def disconnect(s: Session, acc: SocialAccount) -> None:
    """Accès révoqué chez TikTok (au mieux) et compte supprimé ; les publications programmées sont annulées."""
    st = get_settings()
    try:
        tiktok.revoke(secretbox.open_(acc.access_token), st.tiktok_client_key, st.tiktok_client_secret)
    except (tiktok.TikTokError, secretbox.SecretError) as e:
        log.info("compte TikTok %s : révocation impossible (%s)", acc.id, e)
    for post in s.scalars(select(SocialPost).where(SocialPost.account_id == acc.id, SocialPost.state == "scheduled")):
        post.state, post.error = "cancelled", "compte TikTok déconnecté"
    s.delete(acc)
    s.flush()


def account_view(acc: SocialAccount | None) -> dict | None:
    if acc is None:
        return None
    return {"platform": acc.platform, "display_name": acc.display_name, "avatar": acc.avatar, "status": acc.status}


# ---------------------------------------------------------------------------------------------------- publications

class PostRefused(Exception):
    """Publication refusée avant envoi : `code` stable pour le site, message lisible."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass
class PostRequest:
    mode: str                      # direct | draft
    caption: str = ""
    privacy: str | None = None
    allow_comment: bool = False
    allow_duet: bool = False
    allow_stitch: bool = False
    brand_organic: bool = False
    brand_content: bool = False
    scheduled_at: datetime | None = None


def caption_length(text: str) -> int:
    """Longueur comptée par TikTok (unités UTF-16)."""
    return len(text.encode("utf-16-le")) // 2


def check_request(req: PostRequest, creator: tiktok.Creator, clip_duration_s: float, now: datetime) -> datetime:
    """Règles de TikTok et de Clipy ; renvoie la date d'envoi. PostRefused sinon."""
    if req.mode not in ("direct", "draft"):
        raise PostRefused("mode", "mode de publication inconnu")
    if caption_length(req.caption) > tiktok.CAPTION_MAX:
        raise PostRefused("caption_too_long", f"légende de plus de {tiktok.CAPTION_MAX} caractères")
    if creator.max_duration_s and clip_duration_s > creator.max_duration_s + 0.5:
        raise PostRefused("too_long", f"clip plus long que ce que ce compte peut publier ({creator.max_duration_s} s)")
    if req.mode == "direct":
        if req.privacy not in creator.privacy_options:
            raise PostRefused("privacy", "choisis qui peut voir la vidéo")
        if req.brand_content and req.privacy == "SELF_ONLY":
            raise PostRefused("branded_private", "un contenu de marque ne peut pas être privé")
        if (req.allow_comment and creator.comment_disabled) or (req.allow_duet and creator.duet_disabled) \
                or (req.allow_stitch and creator.stitch_disabled):
            raise PostRefused("interaction", "réglage d'interaction désactivé sur ce compte")
    if req.scheduled_at is None:
        return now
    at = req.scheduled_at if req.scheduled_at.tzinfo else req.scheduled_at.replace(tzinfo=timezone.utc)
    if at < now + MIN_DELAY - timedelta(minutes=1) or at > now + MAX_DELAY:
        raise PostRefused("schedule", "programme entre 5 minutes et 30 jours à l'avance")
    return at


def create_post(s: Session, user: AppUser, clip: Clip, acc: SocialAccount, req: PostRequest,
                creator: tiktok.Creator, clip_duration_s: float, now: datetime | None = None) -> SocialPost:
    now = now or utcnow()
    at = check_request(req, creator, clip_duration_s, now)
    busy = s.scalar(select(SocialPost.id).where(SocialPost.clip_id == clip.id, SocialPost.account_id == acc.id,
                                                SocialPost.state.in_(ACTIVE)))
    if busy is not None:
        raise PostRefused("already", "une publication de ce clip est déjà en cours ou programmée")
    direct = req.mode == "direct"
    post = SocialPost(user_id=user.id, clip_id=clip.id, account_id=acc.id, platform=PLATFORM, mode=req.mode,
                      caption=req.caption.strip(), privacy=req.privacy if direct else None,
                      allow_comment=direct and req.allow_comment, allow_duet=direct and req.allow_duet,
                      allow_stitch=direct and req.allow_stitch, brand_organic=direct and req.brand_organic,
                      brand_content=direct and req.brand_content, scheduled_at=at,
                      scheduled=req.scheduled_at is not None, state="scheduled", attempts=0)
    s.add(post)
    s.flush()
    return post


def cancel(post: SocialPost) -> None:
    if post.state != "scheduled" or post.locked_until is not None:
        raise PostRefused("not_cancellable", "l'envoi a déjà commencé")
    post.state, post.error = "cancelled", None


def reschedule(post: SocialPost, at: datetime, now: datetime | None = None) -> None:
    now = now or utcnow()
    if post.state != "scheduled" or post.locked_until is not None:
        raise PostRefused("not_cancellable", "l'envoi a déjà commencé")
    at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
    if at < now + MIN_DELAY - timedelta(minutes=1) or at > now + MAX_DELAY:
        raise PostRefused("schedule", "programme entre 5 minutes et 30 jours à l'avance")
    post.scheduled_at, post.scheduled = at, True


def post_view(post: SocialPost) -> dict:
    return {"id": post.id, "clip_id": post.clip_id, "mode": post.mode, "state": post.state,
            "scheduled_at": post.scheduled_at.isoformat(), "scheduled": post.scheduled, "error": post.error,
            "post_id": post.post_id, "privacy": post.privacy, "caption": post.caption,
            "created_at": post.created_at.isoformat() if post.created_at else None,
            "caption_token": caption_token(post.id) if post.mode == "draft" and post.caption else None}


# Brouillon : TikTok n'accepte pas de légende avec une vidéo envoyée en brouillon. La description est donc copiée
# depuis une petite page publique (ouverte sur le téléphone par QR code), désignée par un jeton signé, sans connexion.

def _caption_sig(post_id: int) -> str:
    key = (get_settings().token_key or "clipy").encode()
    return hmac.new(key, f"caption:{post_id}".encode(), hashlib.sha256).hexdigest()[:24]


def caption_token(post_id: int) -> str:
    return f"{post_id}-{_caption_sig(post_id)}"   # sans point : le proxy du site ignore les adresses à point


def post_for_caption(s: Session, token: str, now: datetime | None = None) -> SocialPost | None:
    """Brouillon désigné par un jeton valide, de moins de 14 jours ; sinon None."""
    pid, _, sig = token.partition("-")
    if not pid.isdigit() or not hmac.compare_digest(sig, _caption_sig(int(pid))):
        return None
    post = s.get(SocialPost, int(pid))
    if post is None or post.mode != "draft" or not post.caption:
        return None
    if post.created_at and (now or utcnow()) - post.created_at > CAPTION_LINK_TTL:
        return None
    return post


# ----------------------------------------------------------------------------------------------------------- envoi

def post_info(post: SocialPost) -> dict:
    return {"title": post.caption, "privacy_level": post.privacy, "disable_comment": not post.allow_comment,
            "disable_duet": not post.allow_duet, "disable_stitch": not post.allow_stitch,
            "brand_content_toggle": post.brand_content, "brand_organic_toggle": post.brand_organic}


def _claim(s: Session, now: datetime) -> SocialPost | None:
    """Publication due ou dont le bail a expiré (envoi interrompu par un redémarrage), réservée pour 10 min."""
    post = s.scalar(select(SocialPost).where(or_(
        (SocialPost.state == "scheduled") & (SocialPost.scheduled_at <= now)
        & or_(SocialPost.locked_until.is_(None), SocialPost.locked_until < now),
        (SocialPost.state == "sending") & (SocialPost.locked_until < now)))
        .order_by(SocialPost.scheduled_at).limit(1).with_for_update(skip_locked=True))
    if post is None:
        return None
    post.state, post.locked_until = "sending", now + LEASE
    post.attempts += 1
    return post


def _finish(s: Session, post: SocialPost, state: str, *, error: str | None = None, post_id: str | None = None) -> None:
    post.state, post.locked_until, post.next_check_at = state, None, None
    post.error = error
    if post_id:
        post.post_id = post_id
    if state == "failed" and post.scheduled:
        _mail_failure(s, post)


def _mail_failure(s: Session, post: SocialPost) -> None:
    user = s.get(AppUser, post.user_id)
    clip = s.get(Clip, post.clip_id)
    if user is None or clip is None:
        return
    mailer.queue(s, user.email, "tiktok_failed", user.locale, username=user.username,
                 title=(post.caption or clip.moment.title_idea or "—")[:80], reason=post.error or "—",
                 link=site_links.link("clips", user.locale, clip=str(clip.id)))


def _retry_or_fail(s: Session, post: SocialPost, error: str, now: datetime) -> None:
    if post.attempts < MAX_ATTEMPTS:
        post.state, post.locked_until, post.error = "scheduled", None, error
        post.scheduled_at = now + RETRY_DELAYS[min(post.attempts, len(RETRY_DELAYS)) - 1]
        post.publish_id = None
        log.info("publication %s : nouvel essai (%s)", post.id, error)
    else:
        _finish(s, post, "failed", error=error)
        log.warning("publication %s : échec (%s)", post.id, error)


def _apply_status(s: Session, post: SocialPost, st: tiktok.Status, now: datetime) -> None:
    if st.status == "PUBLISH_COMPLETE":
        _finish(s, post, "published", post_id=st.post_id)
    elif st.status == "SEND_TO_USER_INBOX":
        _finish(s, post, "inbox")
    elif st.status == "FAILED":
        _finish(s, post, "failed", error=f"refusé par TikTok ({st.fail_reason or 'sans raison'})")
    elif post.processing_since is not None and now - post.processing_since > PROCESSING_MAX:
        _finish(s, post, "failed", error="TikTok n'a pas fini de traiter la vidéo en une heure")
    else:
        post.state, post.locked_until, post.next_check_at = "processing", None, now + CHECK_EVERY
        post.processing_since = post.processing_since or now


def _render_key(s: Session, clip: Clip) -> str | None:
    from clipfactory.api.me import current_render
    _, row = current_render(s, clip)
    return row.path if row is not None else None


def send(sf: sessionmaker[Session], post_id: int, now_fn=utcnow) -> None:
    """Envoi d'une publication réservée : chaque étape est validée en base (une reprise sait où elle en était)."""
    with sf() as s:
        post = s.get(SocialPost, post_id)
        acc = s.get(SocialAccount, post.account_id) if post.account_id else None
        if acc is None:
            _finish(s, post, "failed", error="compte TikTok déconnecté")
            s.commit()
            return
        try:
            token = fresh_token(s, acc, now_fn())
            if post.publish_id:          # reprise après une interruption : TikTok a déjà la publication
                st = tiktok.status(token, post.publish_id)
                if st.status == "FAILED" or not st.status:
                    _retry_or_fail(s, post, "envoi interrompu", now_fn())
                else:
                    _apply_status(s, post, st, now_fn())
                s.commit()
                return
            if post.mode == "direct":
                creator = tiktok.creator_info(token, private_only=not get_settings().tiktok_audited)
                if post.privacy not in creator.privacy_options:
                    _finish(s, post, "failed", error="confidentialité choisie plus permise par ce compte")
                    s.commit()
                    return
            key = _render_key(s, s.get(Clip, post.clip_id))
            if key is None:
                _finish(s, post, "failed", error="rendu du clip introuvable (expiré ou en cours)")
                s.commit()
                return
            s.commit()                   # jeton renouvelé gardé même si l'envoi échoue
        except Reconnect as e:
            _finish(s, post, "failed", error=f"compte TikTok à reconnecter ({e})")
            s.commit()
            return
        except tiktok.TikTokError as e:
            if e.retry:
                _retry_or_fail(s, post, str(e), now_fn())
            else:
                _finish(s, post, "failed", error=str(e))
            s.commit()
            return
        info = post_info(post) if post.mode == "direct" else None
    with tempfile.TemporaryDirectory(prefix="tiktok-") as tmp:
        path = Path(tmp) / "clip.mp4"
        try:
            blobstore.get_file(key, path)
            publish_id, upload_url = tiktok.init_upload(token, path.stat().st_size, post_info=info)
            with sf() as s:
                post = s.get(SocialPost, post_id)
                post.publish_id = publish_id
                s.commit()
            tiktok.upload(upload_url, path)
        except (tiktok.TikTokError, blobstore.StorageNotFound, OSError) as e:
            with sf() as s:
                post = s.get(SocialPost, post_id)
                retry = isinstance(e, OSError) or (isinstance(e, tiktok.TikTokError) and e.retry)
                msg = str(e) if isinstance(e, tiktok.TikTokError) else f"fichier du clip : {type(e).__name__}"
                if retry:
                    _retry_or_fail(s, post, msg, now_fn())
                else:
                    _finish(s, post, "failed", error=msg)
                s.commit()
            return
    with sf() as s:
        post = s.get(SocialPost, post_id)
        now = now_fn()
        post.state, post.locked_until = "processing", None
        post.processing_since, post.next_check_at = now, now + timedelta(seconds=5)
        s.commit()
    log.info("publication %s : fichier envoyé à TikTok", post_id)


def check(sf: sessionmaker[Session], now: datetime) -> bool:
    """Lit l'état d'une publication en traitement chez TikTok (la plus en retard) ; False s'il n'y en a pas."""
    with sf() as s:
        post = s.scalar(select(SocialPost).where(SocialPost.state == "processing", SocialPost.next_check_at <= now)
                        .order_by(SocialPost.next_check_at).limit(1).with_for_update(skip_locked=True))
        if post is None:
            return False
        acc = s.get(SocialAccount, post.account_id) if post.account_id else None
        if acc is None:
            _finish(s, post, "failed", error="compte TikTok déconnecté")
            s.commit()
            return True
        try:
            _apply_status(s, post, tiktok.status(fresh_token(s, acc, now), post.publish_id), now)
        except Reconnect as e:
            _finish(s, post, "failed", error=f"compte TikTok à reconnecter ({e})")
        except tiktok.TikTokError as e:
            if post.processing_since is not None and now - post.processing_since > PROCESSING_MAX:
                _finish(s, post, "failed", error=str(e))
            else:
                post.next_check_at = now + CHECK_EVERY
        s.commit()
        return True


def step(sf: sessionmaker[Session], now_fn=utcnow) -> bool:
    """Un envoi ou une lecture d'état ; False si rien n'était à faire."""
    with sf() as s:
        post = _claim(s, now_fn())
        post_id = post.id if post else None
        s.commit()
    if post_id is not None:
        send(sf, post_id, now_fn)
        return True
    return check(sf, now_fn())


def loop(sf: sessionmaker[Session]) -> None:
    """Boucle du worker-io : s'arrête à la demande d'arrêt, après l'envoi en cours (attendue au déploiement)."""
    if not get_settings().tiktok_enabled:
        return
    while not STOP.is_set():
        try:
            worked = step(sf)
        except Exception:
            log.exception("publications TikTok")
            worked = False
        if not worked:
            STOP.wait(POLL_S)
