"""Tables de l'usine. Les gros fichiers restent sur disque ; la base garde leurs chemins et ce qu'on interroge."""
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSONB, list[str]: ARRAY(String)}


class TaskKind(StrEnum):
    INGEST = "ingest"
    TRANSCRIBE = "transcribe"
    SELECT = "select"
    METADATA = "metadata"
    REFINE = "refine"
    ANALYZE = "analyze"
    RENDER = "render"
    QA = "qa"
    CLEANUP = "cleanup"


GPU_KINDS: frozenset[TaskKind] = frozenset(
    {TaskKind.TRANSCRIBE, TaskKind.REFINE, TaskKind.ANALYZE, TaskKind.RENDER, TaskKind.QA})
IO_KINDS: frozenset[TaskKind] = frozenset(TaskKind) - GPU_KINDS


class TaskState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"
    WAITING_QUOTA = "waiting_quota"


OPEN_TASK_STATES = (TaskState.PENDING, TaskState.RUNNING, TaskState.WAITING_QUOTA)


class VideoState(StrEnum):
    QUEUED = "queued"
    PROCESSING = "processing"
    DONE = "done"
    NO_CLIPS = "no_clips"
    DUPLICATE = "duplicate"
    FAILED = "failed"


class ClipState(StrEnum):
    ANALYZING = "analyzing"
    TO_REVIEW = "to_review"
    AUTO_REJECTED = "auto_rejected"
    APPROVED = "approved"
    REJECTED = "rejected"
    PUBLISHED = "published"


def _now_col() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class Template(Base):
    __tablename__ = "template"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    config: Mapped[dict[str, Any]] = mapped_column(default=dict)


class Profile(Base):
    __tablename__ = "profile"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("template.id"))
    platforms: Mapped[list[str]]
    rules: Mapped[dict[str, Any]] = mapped_column(default=dict)
    template: Mapped[Template] = relationship()


class AppUser(Base):
    """Compte du site (e-mail normalisé en minuscules)."""
    __tablename__ = "app_user"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(Text, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    locale: Mapped[str] = mapped_column(String(2), default="fr", server_default="fr")
    username: Mapped[str] = mapped_column(String(24), unique=True)          # minuscules, voir clipfactory/usernames.py
    display_name: Mapped[str | None] = mapped_column(String(50), default=None)
    created_at: Mapped[datetime] = _now_col()


class UserSession(Base):
    """Session ouverte : seul le SHA-256 du jeton du cookie est conservé."""
    __tablename__ = "user_session"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = _now_col()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    user: Mapped[AppUser] = relationship()


class LoginAttempt(Base):
    """Échec de connexion, pour limiter les essais de mots de passe par e-mail."""
    __tablename__ = "login_attempt"
    __table_args__ = (Index("ix_login_attempt_email_at", "email", "at"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime] = _now_col()


class Feedback(Base):
    """Retour d'un utilisateur (bug ou idée) envoyé depuis la page d'aide."""
    __tablename__ = "feedback"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(10))
    message: Mapped[str] = mapped_column(Text)
    page: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = _now_col()
    user: Mapped[AppUser] = relationship()


class Video(Base):
    __tablename__ = "video"
    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str | None] = mapped_column(Text)
    source_path: Mapped[str | None] = mapped_column(Text)
    sha256: Mapped[str | None] = mapped_column(String(64), unique=True)
    title: Mapped[str | None] = mapped_column(Text)
    channel: Mapped[str | None] = mapped_column(Text)
    duration_s: Mapped[float | None]
    fps: Mapped[float | None]
    fps_str: Mapped[str | None] = mapped_column(String(20))
    width: Mapped[int | None]
    height: Mapped[int | None]
    language: Mapped[str | None] = mapped_column(String(8))
    profile_id: Mapped[int] = mapped_column(ForeignKey("profile.id"))
    state: Mapped[str] = mapped_column(String(20), default=VideoState.QUEUED)
    error: Mapped[str | None] = mapped_column(Text)
    duplicate_of: Mapped[int | None] = mapped_column(ForeignKey("video.id"))
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id", ondelete="SET NULL"))
    # webcam incrustée (mise en page camsplit) : None = pas encore cherchée, [x, y, w, h] en pixels source =
    # détectée à l'analyse ou corrigée à la main, [] = pas de webcam (détection sans résultat ou forcé)
    cam_box: Mapped[list[int] | None] = mapped_column(JSONB)
    source_expired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # source supprimée (rétention)
    created_at: Mapped[datetime] = _now_col()
    profile: Mapped[Profile] = relationship()
    owner: Mapped[AppUser | None] = relationship()
    clips: Mapped[list["Clip"]] = relationship(back_populates="video", order_by="Clip.id")


class Moment(Base):
    __tablename__ = "moment"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("video.id", ondelete="CASCADE"))
    start_s: Mapped[float]
    end_s: Mapped[float]
    score: Mapped[float]
    hook: Mapped[str] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    title_idea: Mapped[str] = mapped_column(Text)
    flags: Mapped[list[str]]
    selected: Mapped[bool]
    rejection_reason: Mapped[str | None] = mapped_column(String(40))
    prompt_version: Mapped[str] = mapped_column(String(40))


class Clip(Base):
    __tablename__ = "clip"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("video.id", ondelete="CASCADE"))
    moment_id: Mapped[int] = mapped_column(ForeignKey("moment.id", ondelete="CASCADE"), unique=True)
    start_s: Mapped[float]
    end_s: Mapped[float]
    plan_path: Mapped[str | None] = mapped_column(Text)  # clé du plan dans le stockage objet
    plan_version: Mapped[str | None] = mapped_column(String(40))
    qa_score: Mapped[float | None]
    qa_report: Mapped[dict[str, Any] | None]
    state: Mapped[str] = mapped_column(String(20), default=ClipState.ANALYZING)
    hook_keyword: Mapped[str | None] = mapped_column(Text)  # mot-clé de l'accroche, choisi par le cerveau
    files_expired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # fichiers supprimés (rétention)
    video: Mapped[Video] = relationship(back_populates="clips")
    moment: Mapped[Moment] = relationship()
    metadata_rows: Mapped[list["ClipMetadata"]] = relationship(order_by="ClipMetadata.platform")


class ClipEdit(Base):
    """Montage d'un clip (retouches de l'éditeur) ; `data` vide = retour à l'automatique."""
    __tablename__ = "clip_edit"
    id: Mapped[int] = mapped_column(primary_key=True)
    clip_id: Mapped[int] = mapped_column(ForeignKey("clip.id", ondelete="CASCADE"), unique=True)
    version: Mapped[int] = mapped_column(default=0)
    data: Mapped[dict[str, Any] | None]
    # mis à jour à chaque enregistrement (ou retour à l'automatique) du montage
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())


class ClipMetadata(Base):
    __tablename__ = "clip_metadata"
    __table_args__ = (UniqueConstraint("clip_id", "platform"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    clip_id: Mapped[int] = mapped_column(ForeignKey("clip.id", ondelete="CASCADE"))
    platform: Mapped[str] = mapped_column(String(20))
    title: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    hashtags: Mapped[list[str]]
    edited: Mapped[bool] = mapped_column(default=False)
    prompt_version: Mapped[str | None] = mapped_column(String(40))


class Render(Base):
    __tablename__ = "render"
    __table_args__ = (UniqueConstraint("clip_id", "template_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    clip_id: Mapped[int] = mapped_column(ForeignKey("clip.id", ondelete="CASCADE"))
    template_id: Mapped[int] = mapped_column(ForeignKey("template.id"))
    path: Mapped[str] = mapped_column(Text)  # clé du fichier dans le stockage objet
    duration_s: Mapped[float]
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = _now_col()  # date du dernier rendu (mise à jour à chaque rendu : base de la rétention des fichiers du clip)


class Task(Base):
    __tablename__ = "task"
    __table_args__ = (Index("ix_task_claim", "state", "kind", "not_before"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    video_id: Mapped[int | None] = mapped_column(ForeignKey("video.id", ondelete="CASCADE"))
    clip_id: Mapped[int | None] = mapped_column(ForeignKey("clip.id", ondelete="CASCADE"))
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    state: Mapped[str] = mapped_column(String(20), default=TaskState.PENDING)
    attempts: Mapped[int] = mapped_column(default=0)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    not_before: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now_col()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None]


class BrainCall(Base):
    __tablename__ = "brain_call"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("task.id", ondelete="SET NULL"))
    stage: Mapped[str] = mapped_column(String(20))
    backend: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(60))
    prompt_version: Mapped[str] = mapped_column(String(40))
    duration_ms: Mapped[int]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    ok: Mapped[bool]
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now_col()
