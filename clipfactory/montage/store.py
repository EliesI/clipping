"""Lecture et écriture versionnées du montage d'un clip (concurrence optimiste)."""
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from clipfactory.db.models import ClipEdit
from clipfactory.montage.model import Montage


class VersionConflict(Exception):
    """Le montage a été modifié ailleurs depuis la version lue."""


def _row(s: Session, clip_id: int, lock: bool = False) -> ClipEdit | None:
    q = select(ClipEdit).where(ClipEdit.clip_id == clip_id)
    return s.scalar(q.with_for_update() if lock else q)


def get_montage(s: Session, clip_id: int) -> tuple[Montage | None, int]:
    row = _row(s, clip_id)
    if row is None:
        return None, 0
    return (Montage.model_validate(row.data) if row.data else None), row.version


def _write(s: Session, clip_id: int, data: dict | None, expected_version: int) -> int:
    row = _row(s, clip_id, lock=True)
    current = row.version if row else 0
    if current != expected_version:
        raise VersionConflict(f"version {expected_version} périmée (actuelle : {current})")
    row = row or ClipEdit(clip_id=clip_id, version=0)
    row.version, row.data = current + 1, data
    try:
        with s.begin_nested():  # savepoint : la session reste utilisable après un conflit
            s.add(row)
            s.flush()
    except IntegrityError as exc:  # première création concurrente (clip_id unique)
        raise VersionConflict("montage créé ailleurs entre-temps : recharger") from exc
    return row.version


def save_montage(s: Session, clip_id: int, montage: Montage, expected_version: int) -> int:
    return _write(s, clip_id, montage.model_dump(mode="json"), expected_version)


def clear_montage(s: Session, clip_id: int, expected_version: int) -> int:
    return _write(s, clip_id, None, expected_version)
