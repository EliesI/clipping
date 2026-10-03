"""État du service pour la surveillance externe et deploy.sh (spec D4 §7) : base, stockage, âge de la plus vieille
tâche en attente. Public, sans donnée personnelle."""
from datetime import datetime, timezone

from fastapi import APIRouter, Response
from sqlalchemy import func, or_, select, text

from clipfactory import blobstore
from clipfactory.api.deps import SessionDep
from clipfactory.db.models import Task, TaskState

router = APIRouter()


@router.get("/health")
def health(s: SessionDep, response: Response) -> dict:
    db = True
    oldest = None
    try:
        s.execute(text("SELECT 1"))
        now = datetime.now(timezone.utc)
        created = s.scalar(select(func.min(Task.created_at)).where(
            Task.state == TaskState.PENDING, or_(Task.not_before.is_(None), Task.not_before <= now)))
        oldest = round((now - created).total_seconds()) if created else 0
    except Exception:
        db = False
        s.rollback()
    storage = blobstore.ping()
    ok = db and storage
    if not ok:
        response.status_code = 503
    return {"status": "ok" if ok else "error", "db": db, "storage": storage, "oldest_pending_s": oldest}
