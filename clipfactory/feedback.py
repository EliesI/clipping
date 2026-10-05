"""Pilotage du choix des clips : journal des actions des utilisateurs (choix des moments proposés, lectures,
téléchargements, retouches des clips), lu par `clip stats` pour mesurer les moments ratés, les mauvais moments et les
mauvaises coupes, par version de l'algorithme.

Capture côté serveur, dans la transaction de l'action, sous un point de sauvegarde : un événement qui ne peut pas
être écrit ne bloque jamais l'action. Données internes (mention dans la politique de confidentialité), effacées
avec le compte, purgées après 24 mois."""
import hashlib
import logging
import os
from datetime import datetime, timedelta, timezone
from functools import lru_cache

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from clipfactory.db.models import FeedbackEvent
from clipfactory.settings import get_settings

log = logging.getLogger(__name__)
RETENTION = timedelta(days=730)


def record(s: Session, kind: str, *, user_id: int, video_id: int | None = None, clip_id: int | None = None,
           moment_id: int | None = None, data: dict | None = None, algo: str | None = None) -> bool:
    try:
        with s.begin_nested():
            s.add(FeedbackEvent(kind=kind, user_id=user_id, video_id=video_id, clip_id=clip_id,
                                moment_id=moment_id, data=data or {}, algo=algo))
        return True
    except Exception:  # noqa: BLE001 — la mesure ne bloque jamais l'action
        log.exception("événement %s non enregistré", kind)
        return False


def recent(s: Session, kind: str, user_id: int, clip_id: int | None, within: timedelta) -> bool:
    """Un événement identique existe-t-il déjà dans la fenêtre (déduplication des lectures, téléchargements) ?"""
    since = datetime.now(timezone.utc) - within
    q = select(FeedbackEvent.id).where(FeedbackEvent.kind == kind, FeedbackEvent.user_id == user_id,
                                       FeedbackEvent.at > since)
    q = q.where(FeedbackEvent.clip_id.is_(None) if clip_id is None else FeedbackEvent.clip_id == clip_id)
    return s.scalar(q.limit(1)) is not None


@lru_cache(maxsize=1)
def algo_version() -> str:
    """« prompt propose | empreinte des réglages de détection | commit » : de quoi comparer deux versions."""
    from clipfactory.brain.prompts import load_prompt
    try:
        _, prompt = load_prompt("propose")
    except Exception:  # noqa: BLE001
        prompt = "?"
    path = get_settings().config_dir / "moments.yaml"
    conf = hashlib.sha256(path.read_bytes()).hexdigest()[:8] if path.exists() else "absent"
    return f"{prompt}|{conf}|{os.environ.get('CLIPY_REVISION', 'dev')[:12]}"


def purge(s: Session, older_than: timedelta = RETENTION) -> int:
    cutoff = datetime.now(timezone.utc) - older_than
    return s.execute(delete(FeedbackEvent).where(FeedbackEvent.at < cutoff)).rowcount
