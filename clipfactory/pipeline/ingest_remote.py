"""Étape ingest_remote : la même ingestion d'un lien, téléchargé sur le PC (IP résidentielle : YouTube bloque les
serveurs), en trois temps (voir steps.py). Le worker télécharge, décrit et publie la source ; le serveur détecte les
doublons, vérifie la durée payée et remplit les colonnes."""
from sqlalchemy.orm import Session

from clipfactory.db.models import Task, Video, VideoState
from clipfactory.errors import PermanentError
from clipfactory.media import VideoInfo
from clipfactory.pipeline.ingest import fetch_url, finish_ingest, probe_source, section_of, sha256_file
from clipfactory.pipeline.steps import run_local
from clipfactory.storage import source_key
from clipfactory.workspace import Workspace


def build_inputs(s: Session, task: Task) -> dict:
    video = s.get(Video, task.video_id)
    if not video.url:
        raise PermanentError("téléchargement distant sans lien")
    section = section_of(video)
    return {"video_id": video.id, "url": video.url, "section": list(section) if section else None}


def compute(inputs: dict, ws: Workspace) -> dict:
    section = tuple(inputs["section"]) if inputs["section"] else None
    path, info = fetch_url(inputs["url"], ws, section)
    digest = sha256_file(path)
    media = probe_source(path)
    # publiée tout de suite : le serveur la retire si c'est un doublon ou si elle dépasse la durée payée
    ws.publish(path, source_key(inputs["video_id"]), "video/mp4")
    return {"title": info.get("title"), "channel": info.get("channel") or info.get("uploader"), "sha256": digest,
            "width": media.width, "height": media.height, "fps": media.fps, "fps_str": media.fps_str,
            "duration": media.duration}


def apply_result(s: Session, task: Task, result: dict) -> None:
    video = s.get(Video, task.video_id)
    video.state = VideoState.PROCESSING
    video.title = result["title"] or video.title
    video.channel = result["channel"]
    finish_ingest(s, video, result["sha256"], VideoInfo(result["width"], result["height"], result["fps"],
                                                        result["fps_str"], result["duration"]))


def ingest_remote(s: Session, task: Task) -> None:
    run_local(s, task, build_inputs, compute, apply_result)
