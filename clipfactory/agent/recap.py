"""Notifications Telegram de l'agent : une ligne par tranche analysée, puis le récapitulatif de fin de passe."""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from clipfactory import site_links
from clipfactory.agent.config import AgentConfig
from clipfactory.api.me import clip_status, current_render
from clipfactory.db.models import AgentRun, AgentVod, Clip, ClipState, Video


def _hm(t: float) -> str:
    t = int(t)
    return f"{t // 3600:02d}:{t % 3600 // 60:02d}"


def chunk_line(vod: AgentVod, start: float, end: float, moments: int, clips: int) -> str:
    return f"✂️ {vod.streamer} — {vod.title or 'Rediffusion'} [{_hm(start)}→{_hm(end)}] : {moments} moments, " \
           f"{clips} clips lancés"


def ready_clips(s: Session, run: AgentRun) -> dict[str, dict[str, int]]:
    """Clips des passages de la passe au rendu prêt, par streamer : `ready`, et `no_webcam` (mise en page camsplit
    sans webcam trouvée : rendu sans la webcam, écarté)."""
    rows = s.execute(select(Clip, Video).join(Video, Clip.video_id == Video.id)
                     .where(Video.agent_run_id == run.id, Video.passage.is_(True),
                            Clip.state.in_((ClipState.TO_REVIEW, ClipState.APPROVED))).order_by(Clip.id)).all()
    out: dict[str, dict[str, int]] = {}
    for clip, video in rows:
        if current_render(s, clip)[1] is None or clip_status(s, clip) not in ("ready", "to_review"):
            continue
        n = out.setdefault((video.channel or "").casefold(), {"ready": 0, "no_webcam": 0})
        if video.profile.template.config.get("layout") == "camsplit" and not video.cam_box:
            n["no_webcam"] += 1
        else:
            n["ready"] += 1
    return out


def remaining(s: Session) -> dict[str, int]:
    """Rediffusions suivies pas encore finies, par streamer."""
    rows = s.execute(select(AgentVod.streamer, func.count()).where(AgentVod.done.is_(False))
                     .group_by(AgentVod.streamer)).all()
    return {login.casefold(): n for login, n in rows}


def recap(run: AgentRun, cfg: AgentConfig) -> str:
    sm = run.summary or {}
    per = sm.get("streamers") or {}
    clips = sm.get("clips") or {}
    left = sm.get("remaining") or {}
    total = sum(c.get("ready", 0) for c in clips.values())
    lines = [f"🤖 Agent Clipy : passe {run.id} finie — {total} clip(s) prêt(s)"]
    vods = {k: n for k, n in (sm.get("vods") or {}).items() if n}
    if vods:
        lines.append("Nouvelles rediffusions : " + " · ".join(f"{k} {n}" for k, n in vods.items()))
    for st in cfg.streamers:
        key = st.login.casefold()
        p, c = per.get(key) or {}, clips.get(key) or {}
        if not p and not c and not left.get(key):
            continue
        line = (f"• {st.login} : {p.get('chunks', 0)} tranche(s), {p.get('seconds', 0) / 3600:.1f} h analysées, "
                f"{c.get('ready', 0)} clip(s) prêt(s)")
        if c.get("no_webcam"):
            line += f", {c['no_webcam']} sans webcam"
        line += f" ; rediffusions : {p.get('vods_done', 0)} finie(s)"
        if p.get("vods_abandoned"):
            line += f", {p['vods_abandoned']} abandonnée(s)"
        line += f", {left.get(key, 0)} restante(s)"
        lines.append(line)
    if sm.get("skipped_chunks"):
        lines.append(f"Tranches abandonnées après échecs répétés : {sm['skipped_chunks']}")
    if sm.get("launch_failed"):
        lines.append(f"Rediffusions dont la tranche n'a pas pu être lancée : {len(sm['launch_failed'])}")
    if sm.get("credits_alerted"):
        lines.append("⚠️ Crédits insuffisants pendant la passe : tranches en attente")
    if sm.get("discover_errors"):
        lines.append(f"Rediffusions illisibles : {sm['discover_errors']}")
    if sm.get("closed_tasks"):
        lines.append(f"Tâches closes à l'échéance : {sm['closed_tasks']}")
    lines.append(f"Clips : {site_links.link('clips', 'fr')}")
    return "\n".join(lines)
