"""Étape preanalyze : vidéo longue → moments proposés pour l'écran de choix (détection : clips des spectateurs, chat,
son, « clippez », Opus). Ne télécharge que l'audio ; un fichier envoyé est lu depuis le stockage."""
import logging

import yt_dlp
from sqlalchemy.orm import Session

from clipfactory import blobstore, credits
from clipfactory.brain.prompts import load_prompt
from clipfactory.db.models import BrainCall, Moment, Task, Video, VideoState
from clipfactory.errors import PermanentError
from clipfactory.moments.config import load_config
from clipfactory.moments.detect import Source, detect, parse_source
from clipfactory.moments.propose import hms
from clipfactory.settings import get_settings
from clipfactory.storage import is_upload_key, source_key, upload_meta_key
from clipfactory.workspace import workspace

log = logging.getLogger(__name__)


def preanalyze(s: Session, task: Task) -> None:
    video = s.get(Video, task.video_id)
    settings = get_settings()
    window = (video.range_start_s, video.range_end_s) if video.range_start_s is not None else None
    if window is None and video.range_end_s is not None:
        window = (0.0, video.range_end_s)
    base = window[0] if window else 0.0
    with workspace(task) as ws:
        if video.url:
            source = parse_source(video.url)
        else:
            local = ws.fetch(video.source_path)
            source = Source("file", str(local))
            if is_upload_key(video.source_path):
                # envoi temporaire (supprimé au bout de 24 h) → source de la vidéo, partagée par tous ses passages
                upload = video.source_path
                ws.publish(local, source_key(video.id), "video/mp4")
                video.source_path = source_key(video.id)
                blobstore.delete(upload)
                blobstore.delete(upload_meta_key(upload))
        try:
            det = detect(source, settings.cache_dir / "moments" / str(video.id), load_config(settings.config_dir),
                         window=window)
        except yt_dlp.utils.DownloadError as e:
            raise PermanentError(f"vidéo inaccessible : {str(e).splitlines()[0][:200]}") from e
    _, version = load_prompt("propose")
    if det.input_tokens or det.output_tokens:
        s.add(BrainCall(task_id=task.id, stage="propose", backend=settings.brain_backend, model=settings.brain_model,
                        prompt_version=version, duration_ms=0, input_tokens=det.input_tokens,
                        output_tokens=det.output_tokens, ok=True))
    for p in det.proposals:
        s.add(Moment(video_id=video.id, start_s=p.start + base, end_s=p.end + base, score=round(p.score, 2), hook="",
                     reason=p.reason, title_idea=(p.title if p.opus else f"Moment à {hms(base + (p.start + p.end) / 2)}")[:200], flags=[], selected=False, prompt_version=version,
                     proposal=True, prechecked=p.prechecked, sources=[{"detail": r} for r in p.reasons]))
    if det.missing:
        log.info("vidéo %s : signaux absents : %s", video.id, "; ".join(det.missing))
    if det.proposals:
        video.state = VideoState.CHOOSING
    else:
        video.state = VideoState.NO_CLIPS
        credits.refund(s, video, "aucun moment trouvé")
    s.flush()
