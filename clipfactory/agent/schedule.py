"""Programmation d'une passe de l'agent : clips prêts, sélection variée, créneaux, description, publication TikTok
directe (hors essai), puis récapitulatif Telegram."""
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory import caption, pilotage, site_links, social, tiktok
from clipfactory.agent.config import AgentConfig, AgentConfigError
from clipfactory.agent.select import Candidate, final_pick, slots
from clipfactory.api.me import clip_status, current_render
from clipfactory.db.models import AgentRun, AppUser, Clip, ClipState, Video
from clipfactory.settings import get_settings

log = logging.getLogger("clipfactory.agent")
MAX_PER_VOD = 2
MARGIN = timedelta(minutes=10)     # premier créneau au plus tôt 10 min après l'échéance
PRIVACY = "PUBLIC_TO_EVERYONE"


def candidates(s: Session, run: AgentRun) -> list[Candidate]:
    """Clips des passages de la passe au rendu prêt, à revoir (ou approuvés)."""
    rows = s.execute(select(Clip, Video).join(Video, Clip.video_id == Video.id)
                     .where(Video.agent_run_id == run.id, Video.passage.is_(True),
                            Clip.state.in_((ClipState.TO_REVIEW, ClipState.APPROVED))).order_by(Clip.id)).all()
    out = []
    for clip, video in rows:
        if current_render(s, clip)[1] is None or clip_status(s, clip) not in ("ready", "to_review"):
            continue
        out.append(Candidate(clip.id, str(video.parent_id or video.url), video.channel or "", clip.moment.score))
    return out


def _publisher(s: Session, owner: AppUser, errors: list[str]):
    """(compte, créateur) TikTok du propriétaire ; None (erreur notée) si la publication directe est impossible."""
    if not get_settings().tiktok_audited:
        errors.append("publication directe indisponible : app TikTok non auditée")
        return None
    acc = social.account_for(s, owner.id)
    if acc is None:
        errors.append("compte TikTok non relié")
        return None
    try:
        token = social.fresh_token(s, acc)
        return acc, tiktok.creator_info(token, private_only=False)
    except (social.Reconnect, tiktok.TikTokError) as e:
        errors.append(f"compte TikTok inutilisable : {e}")
        return None


def _place(s: Session, cand: Candidate, at: datetime, lang: str, owner: AppUser, publisher, now: datetime) -> dict:
    clip = s.get(Clip, cand.clip_id)
    _, row = current_render(s, clip)
    text = caption.generate(s, clip, clipy=True, lang=lang)["description"]
    post_id = None
    if publisher is not None:
        acc, creator = publisher
        req = social.PostRequest(mode="direct", caption=text, privacy=PRIVACY,
                                 allow_comment=not creator.comment_disabled, allow_duet=not creator.duet_disabled,
                                 allow_stitch=not creator.stitch_disabled, brand_organic=True, scheduled_at=at)
        post_id = social.create_post(s, owner, clip, acc, req, creator, row.duration_s, now=now).id
    return {"clip_id": clip.id, "at": at.isoformat(), "streamer": cand.streamer,
            "title": clip.moment.title_idea, "post_id": post_id}


def schedule(s: Session, run: AgentRun, cfg: AgentConfig, now: datetime) -> None:
    """Programme les `clips_per_run` meilleurs clips (remplaçants en cas d'erreur), passe la passe en `done` et
    envoie le récapitulatif."""
    owner = s.scalar(select(AppUser).where(AppUser.email == cfg.owner_email))
    if owner is None:
        raise AgentConfigError(f"compte propriétaire introuvable : {cfg.owner_email}")
    langs = {st.login.casefold(): st.lang for st in cfg.streamers}
    queue = final_pick(candidates(s, run), cfg.clips_per_run + cfg.spares, MAX_PER_VOD)
    times = slots(now, cfg.clips_per_run, cfg.slots, cfg.timezone, max(now, run.deadline_at) + MARGIN)
    errors: list[str] = []
    publisher = None if run.dry_run or not queue else _publisher(s, owner, errors)
    placed: list[dict] = []
    for at in times:
        while queue:
            cand = queue.pop(0)
            try:
                with s.begin_nested():
                    placed.append(_place(s, cand, at, langs.get(cand.streamer.casefold(), "fr"), owner,
                                         publisher, now))
                break
            except Exception as e:                    # dont social.PostRefused : le remplaçant suivant prend le créneau
                log.exception("agent : clip %s non programmé", cand.clip_id)
                errors.append(f"clip {cand.clip_id} : {e}"[:300])
    run.summary = {**(run.summary or {}), "scheduled": placed, "empty_slots": len(times) - len(placed),
                   "errors": errors}
    run.state, run.finished_at = "done", now
    pilotage.notify(s, recap(run, cfg))


def recap(run: AgentRun, cfg: AgentConfig) -> str:
    sm = run.summary or {}
    zone = ZoneInfo(cfg.timezone)
    lines = [f"🤖 Agent Clipy : passe {run.id}" + (" (essai, sans publication)" if run.dry_run else "")]
    vods = sm.get("vods") or {}
    if vods:
        lines.append("Rediffusions : " + " · ".join(f"{k} {n}" for k, n in vods.items()))
    placed = sm.get("scheduled") or []
    if placed:
        lines.append(f"{len(placed)} clip(s) programmé(s) :")
        for p in placed:
            at = datetime.fromisoformat(p["at"]).astimezone(zone)
            link = f"{site_links.link('clips', 'fr')}/{p['clip_id']}"
            unpublished = "" if run.dry_run or p.get("post_id") else " (non publié)"
            lines.append(f"• {at:%d/%m %H:%M} · {p['streamer']} · {p['title']}{unpublished} — {link}")
    else:
        lines.append("⚠️ Aucun clip prêt : rien de programmé")
    if sm.get("empty_slots"):
        n = sm["empty_slots"]
        lines.append(f"{n} créneau vide" if n == 1 else f"{n} créneaux vides")
    if sm.get("discover_errors"):
        lines.append(f"Rediffusions illisibles : {sm['discover_errors']}")
    if sm.get("closed_tasks"):
        lines.append(f"Tâches closes à l'échéance : {sm['closed_tasks']}")
    errors = sm.get("errors") or []
    if errors:
        lines.append(f"Erreurs ({len(errors)}) : " + " ; ".join(errors[:5]))
    return "\n".join(lines)
