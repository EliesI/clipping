"""Administration du stockage : migration de data/videos vers le stockage objet (relançable, data/ intact)."""
import re
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory import blobstore
from clipfactory.db.models import Clip, Render, Video, VideoState
from clipfactory.storage import source_key

# fichiers copiés (clé = chemin relatif à data/) ; debug-*.mp4 seulement avec --with-debug
MIGRATED = re.compile(r"^videos/\d+/(source\.mp4|transcript\.json|speakers\.npy|clips/\d+/(plan\.json|"
                      r"renders/[^/]+\.mp4|subs-[^/]+\.ass|qa\.png|thumb\.jpg|assets/[^/]+))$")
DEBUG = re.compile(r"^videos/\d+/clips/\d+/debug-[^/]+\.mp4$")
KEY = re.compile(r"(videos/\d+/.*)$")


@dataclass
class MigrationReport:
    copied: int = 0
    skipped: int = 0
    converted: int = 0
    missing: list[str] = field(default_factory=list)


def to_key(path: str) -> str:
    """Chemin absolu …/videos/<n>/… → clé videos/<n>/… ; une clé reste inchangée."""
    found = KEY.search(path)
    return found.group(1) if path.startswith("/") and found else path


def migrate(s: Session, data_dir: Path, *, dry_run: bool = False, with_debug: bool = False) -> MigrationReport:
    report = MigrationReport()
    root = data_dir / "videos"
    for path in sorted(p for p in root.rglob("*") if p.is_file()) if root.exists() else []:
        key = path.relative_to(data_dir).as_posix()
        if not (MIGRATED.match(key) or (with_debug and DEBUG.match(key))):
            continue
        info = blobstore.stat(key)
        if info is not None and info.size == path.stat().st_size:
            report.skipped += 1
            continue
        if not dry_run:
            blobstore.put_file(key, path)
        report.copied += 1
    for row in s.scalars(select(Render).where(Render.path.like("/%"))):
        row.path = to_key(row.path)
        report.converted += 1
    for clip in s.scalars(select(Clip).where(Clip.plan_path.like("/%"))):
        clip.plan_path = to_key(clip.plan_path)
        report.converted += 1
    if dry_run:
        s.rollback()
        return report
    s.commit()
    referenced = [r.path for r in s.scalars(select(Render).join(Clip).where(Clip.files_expired_at.is_(None)))]
    referenced += [c.plan_path for c in s.scalars(select(Clip).where(Clip.plan_path.is_not(None),
                                                                     Clip.files_expired_at.is_(None)))]
    referenced += [source_key(v.id) for v in s.scalars(select(Video).where(
        Video.source_expired_at.is_(None), Video.sha256.is_not(None),
        Video.state.not_in([VideoState.FAILED, VideoState.DUPLICATE])))]
    report.missing = sorted(k for k in set(referenced) if not blobstore.exists(k))
    return report
