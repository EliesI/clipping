"""Étape preanalyze : vidéo longue → moments proposés pour l'écran de choix (détection : clips des spectateurs, chat,
son, « clippez », Opus). Ne télécharge que l'audio ; un fichier envoyé est lu depuis le stockage. Trois temps :
voir steps.py ; la détection entière tourne sur le worker GPU."""
import logging
import shutil
import time
from dataclasses import asdict
from pathlib import Path

import yt_dlp
from sqlalchemy.orm import Session

from clipfactory import blobstore, credits, feedback, twitch_auth, youtube_auth
from clipfactory.brain.prompts import load_prompt
from clipfactory.db.models import BrainCall, Moment, Task, Video, VideoState
from clipfactory.errors import PermanentError
from clipfactory.moments.config import load_config
from clipfactory.moments.detect import Source, detect, parse_source
from clipfactory.moments.propose import Proposal, hms
from clipfactory.pipeline.steps import run_local
from clipfactory.settings import get_settings
from clipfactory.storage import is_upload_key, source_key, upload_meta_key
from clipfactory.workspace import Workspace

log = logging.getLogger(__name__)
STALE_CACHE_S = 2 * 86400     # dossier de recherche des moments d'une tâche abandonnée : supprimé après 2 jours


def window_of(video: Video) -> tuple[float, float] | None:
    window = (video.range_start_s, video.range_end_s) if video.range_start_s is not None else None
    if window is None and video.range_end_s is not None:
        window = (0.0, video.range_end_s)
    return window


def build_inputs(s: Session, task: Task) -> dict:
    video = s.get(Video, task.video_id)
    window = window_of(video)
    return {"video_id": video.id, "url": video.url, "source_path": video.source_path,
            "upload": bool(video.source_path) and is_upload_key(video.source_path),
            "window": list(window) if window else None,
            # vidéo de l'agent : sur le PC, son IP résidentielle suffit (ni cookies ni proxy du serveur)
            "youtube": None if video.agent_run_id else youtube_auth.for_inputs(video.url),
            "kind": video.kind, "title": video.title,
            # droit aux cookies Twitch (vidéo de l'agent) ; les cookies eux-mêmes restent dans .env.gpu du PC
            "twitch_auth": bool(video.agent_run_id),
            # tranche d'une rediffusion de l'agent : seuls l'audio et le chat de la plage sont téléchargés
            "section": bool(video.agent_run_id)}


def sweep_cache(root: Path, keep: Path, now: float | None = None) -> None:
    """Dossiers de recherche des moments (`moments/<vidéo>`) restés d'une tâche interrompue, intouchés depuis
    `STALE_CACHE_S` : supprimés (l'éviction du cache ne regarde que les fichiers du premier niveau)."""
    now = time.time() if now is None else now
    if not root.is_dir():
        return
    for d in root.iterdir():
        try:
            if d.is_dir() and d != keep and now - max((f.stat().st_mtime for f in d.rglob("*")),
                                                      default=d.stat().st_mtime) > STALE_CACHE_S:
                shutil.rmtree(d, ignore_errors=True)
        except FileNotFoundError:            # supprimé entre-temps par un autre worker
            continue


def compute(inputs: dict, ws: Workspace) -> dict:
    """Détection complète sur le worker (audio, chat, clips des spectateurs, Opus), sans base. Un envoi temporaire
    est publié comme source de la vidéo mais pas supprimé : une reprise doit pouvoir le relire (apply_result s'en
    charge)."""
    settings = get_settings()
    video_id = inputs["video_id"]
    published = None
    if inputs["url"]:
        source = parse_source(inputs["url"])
    else:
        local = ws.fetch(inputs["source_path"])
        source = Source("file", str(local))
        if inputs["upload"]:
            # envoi temporaire (supprimé au bout de 24 h) → source de la vidéo, partagée par tous ses passages
            published = source_key(video_id)
            ws.publish(local, published, "video/mp4")
    w = inputs["window"]
    if inputs.get("youtube"):
        youtube_auth.use(inputs["youtube"])
    twitch_auth.use(inputs.get("twitch_auth", False))
    cache = settings.cache_dir / "moments" / str(video_id)
    sweep_cache(cache.parent, cache)
    try:
        det = detect(source, cache, load_config(settings.config_dir),
                     window=tuple(w) if w else None, kind=inputs.get("kind"),
                     title=inputs.get("title"), **({"section": True} if inputs.get("section") else {}))
        shutil.rmtree(cache, ignore_errors=True)     # fini : audio et signaux ne resservent plus
    except yt_dlp.utils.DownloadError as e:
        if youtube_auth.is_blocked(str(e)):     # blocage : réessayé (et signalé à l'administrateur par queue.fail)
            raise
        shutil.rmtree(cache, ignore_errors=True)
        raise PermanentError(f"vidéo inaccessible : {str(e).splitlines()[0][:200]}") from e
    finally:
        youtube_auth.use(None)
        twitch_auth.use(False)
    _, version = load_prompt("propose")
    return {"proposals": [asdict(p) for p in det.proposals], "missing": det.missing,
            "input_tokens": det.input_tokens, "output_tokens": det.output_tokens,
            "brain_backend": settings.brain_backend, "brain_model": settings.brain_model,
            "prompt_version": version, "source_key": published, "algo": feedback.algo_version(), "kills": det.kills}


def apply_result(s: Session, task: Task, result: dict) -> None:
    video = s.get(Video, task.video_id)
    window = window_of(video)
    base = window[0] if window else 0.0
    version = result["prompt_version"]
    if result["input_tokens"] or result["output_tokens"]:
        s.add(BrainCall(task_id=task.id, stage="propose", backend=result["brain_backend"],
                        model=result["brain_model"], prompt_version=version, duration_ms=0,
                        input_tokens=result["input_tokens"], output_tokens=result["output_tokens"], ok=True))
    for p in (Proposal(**d) for d in result["proposals"]):
        s.add(Moment(video_id=video.id, start_s=p.start + base, end_s=p.end + base, score=round(p.score, 2), hook="",
                     reason=p.reason, title_idea=(p.title if p.opus else f"Moment à {hms(base + (p.start + p.end) / 2)}")[:200], flags=p.flags, selected=False, prompt_version=version,
                     criteria=p.grid,
                     proposal=True, prechecked=p.prechecked, algo=result.get("algo"),
                     # raisons affichées, puis signaux datés (repères de rythme de l'éditeur, temps de la vidéo)
                     sources=[{"detail": r} for r in p.reasons]
                     + [{"t": round(t + base, 2), "kind": k, "strength": f, "detail": d, "span": rest[0] if rest else 0.0}
                        for t, k, f, d, *rest in p.marks]))
    if result["missing"]:
        log.info("vidéo %s : signaux absents : %s", video.id, "; ".join(result["missing"]))
    if result["source_key"]:
        upload = video.source_path
        video.source_path = result["source_key"]
        if upload and is_upload_key(upload):
            blobstore.delete(upload)
            blobstore.delete(upload_meta_key(upload))
    if result.get("kills"):
        alerted = (video.game or {}).get("alerted")         # jeu inconnu déjà signalé à l'ajout
        video.game = {**result["kills"], "alerted": True} if alerted else result["kills"]
        if not (alerted and result["kills"].get("status") == "unknown_game"):
            game_alert(s, video, result["kills"])
    if result["proposals"]:
        video.state = VideoState.CHOOSING
        from clipfactory.notifications import moments_ready
        moments_ready(s, video, len(result["proposals"]))
    else:
        video.state = VideoState.NO_CLIPS
        credits.refund(s, video, "aucun moment trouvé")
    s.flush()


def game_alert(s: Session, video: Video, kills: dict) -> None:
    """Jeu sans modèle de lecture des kills (ou joueur introuvable) : l'administrateur est prévenu pour l'ajouter
    (config/games.yaml), avec de quoi retrouver la vidéo."""
    if kills.get("status") not in ("unknown_game", "no_player"):
        return
    from clipfactory.alerts import admin_alert
    label = kills.get("category") or kills.get("game") or "jeu inconnu"
    what = "Jeu sans modèle de lecture des kills" if kills["status"] == "unknown_game" else "Joueur non reconnu"
    admin_alert(s, f"jeu à ajouter : {label}"[:80],
                f"{what} : {label}.\nVidéo {video.id} « {video.title or ''} »\n{video.url or video.source_path or ''}\n\n"
                "Ajouter le jeu dans config/games.yaml (zones du fil, compteur ou journal) avec une rediff de référence.")


def early_game_alert(s: Session, video: Video, category: str | None) -> bool:
    """Avant l'analyse : rediff Twitch d'un jeu (sa catégorie) sans modèle de lecture des kills → l'administrateur
    est prévenu tout de suite, pas après la recherche des moments. Sans catégorie (fichier envoyé), le jeu n'est
    connu qu'à l'analyse (alerte d'après l'analyse)."""
    if not category or not category.strip():
        return False
    from clipfactory.moments.kills import load_games
    games = load_games(get_settings().config_dir)
    if any(category.strip().lower() == c.lower() for g in games.values() for c in g.twitch):
        return False
    video.game = {"status": "unknown_game", "category": category.strip(), "alerted": True}
    game_alert(s, video, video.game)
    return True


def preanalyze(s: Session, task: Task) -> None:
    run_local(s, task, build_inputs, compute, apply_result)
