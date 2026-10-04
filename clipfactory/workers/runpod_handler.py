"""Point d'entrée RunPod Serverless de l'image clipy-gpu (`python -m clipfactory.workers.runpod_handler`).

Chaque travail RunPod = une tâche du pipeline poussée par le répartiteur du VPS (gpu_dispatch.py) : le calcul se fait
sans base, les fichiers passent par R2. `{"kind": "ping"}` répond l'état de la machine (`clip runpod check --ping`),
avec `"warm": true` il charge aussi les modèles (premier téléchargement sur le volume réseau)."""
import logging
import os
import shutil

from clipfactory import blobstore, progress
from clipfactory.pipeline.steps import STEPS_VERSION
from clipfactory.settings import get_settings
from clipfactory.workers.remote import execute


def ping(warm: bool = False) -> dict:
    settings = get_settings()
    info: dict = {"revision": os.environ.get("CLIPY_REVISION", "dev"), "steps_version": STEPS_VERSION}
    try:
        import torch
        info["cuda"] = torch.cuda.is_available()
        info["gpu"] = torch.cuda.get_device_name(0) if info["cuda"] else None
    except Exception as e:  # image sans torch (tests) ou pilote absent
        info["cuda"], info["gpu"] = False, f"torch indisponible : {e}"
    models = settings.models_path
    if warm:
        from clipfactory.pipeline.analyze.handler import _detector
        from clipfactory.pipeline.transcribe import whisper_model
        models.mkdir(parents=True, exist_ok=True)
        whisper_model(settings.whisper_model)
        _detector(models)
        info["warm"] = True
    info["models_dir"] = str(models)
    info["models"] = sorted(p.name for p in models.iterdir()) if models.is_dir() else []
    info["storage"] = blobstore.ping()
    # secrets des étapes (pré-analyse, Scribe) : présents ou non, jamais leurs valeurs
    info["elevenlabs"] = bool(settings.elevenlabs_key)
    info["twitch"] = bool(settings.twitch_client_id and settings.twitch_client_secret)
    info["anthropic"] = settings.brain_backend == "anthropic_api" and bool(os.environ.get("ANTHROPIC_API_KEY"))
    info["deno"] = shutil.which("deno") is not None
    return {"ok": True, "result": info}


def handler(job: dict) -> dict:
    payload = job.get("input") or {}
    if payload.get("kind") == "ping":
        return ping(bool(payload.get("warm")))
    try:                      # avancement réel (E3) : lu par le répartiteur dans /status pendant le calcul
        import runpod
        # jamais le 100 % : envoyé à part (fil séparé), il pourrait arriver après le résultat et le remplacer
        progress.use(lambda p: p["pct"] < 100 and runpod.serverless.progress_update(job, p))
    except ImportError:       # tests : pas de SDK RunPod
        progress.use(None)
    try:
        return execute(payload)
    finally:
        progress.use(None)


def main() -> None:
    import runpod   # SDK présent seulement dans l'image GPU de production (extra « runpod »)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    runpod.serverless.start({"handler": handler})


if __name__ == "__main__":
    main()
