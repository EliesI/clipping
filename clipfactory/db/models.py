"""Tables de l'usine. Les fichiers sont dans le stockage objet ; la base garde leurs clés,
les crédits et ce qu'on interroge."""
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    type_annotation_map = {dict[str, Any]: JSONB, list[str]: ARRAY(String)}


class TaskKind(StrEnum):
    INGEST = "ingest"
    INGEST_REMOTE = "ingest_remote"   # même ingestion, exécutée sur le PC (IP résidentielle) : YouTube bloque le VPS
    PREANALYZE = "preanalyze"         # vidéo longue : moments proposés (audio, chat, clips des spectateurs, IA)
    TRANSCRIBE = "transcribe"
    SELECT = "select"
    METADATA = "metadata"
    REFINE = "refine"
    ANALYZE = "analyze"
    RENDER = "render"
    QA = "qa"
    CLEANUP = "cleanup"


GPU_KINDS: frozenset[TaskKind] = frozenset(
    {TaskKind.INGEST_REMOTE, TaskKind.PREANALYZE, TaskKind.TRANSCRIBE, TaskKind.REFINE, TaskKind.ANALYZE, TaskKind.RENDER, TaskKind.QA})
# kinds facturés en temps GPU (le téléchargement sur le PC compte comme l'ingestion : aucun coût GPU)
GPU_BILLED_KINDS: frozenset[TaskKind] = GPU_KINDS - {TaskKind.INGEST_REMOTE}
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
    PREANALYZING = "preanalyzing"   # vidéo longue : recherche des moments en cours
    CHOOSING = "choosing"           # moments proposés, en attente du choix de l'utilisateur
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


class CreditUnit(StrEnum):
    CLIPS = "clips"       # clips créés (1 par moment choisi ou vidéo courte)
    MINUTES = "minutes"   # minutes de vidéo analysées (recherche des moments d'une vidéo longue)


class CreditPool(StrEnum):
    MONTHLY = "monthly"   # quota de la formule, remis à zéro à chaque renouvellement
    PACK = "pack"         # crédits achetés en pack, jamais remis à zéro
    NONE = "none"         # trace d'un compte sans limite : aucun effet sur le solde


class CreditKind(StrEnum):
    GRANT_MONTHLY = "grant_monthly"
    EXPIRE_MONTHLY = "expire_monthly"
    GRANT_PACK = "grant_pack"
    RESERVE = "reserve"
    REFUND = "refund"
    ADJUST = "adjust"
    USAGE_UNLIMITED = "usage_unlimited"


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
    password_hash: Mapped[str | None] = mapped_column(Text)   # None : compte créé par Google, sans mot de passe
    google_sub: Mapped[str | None] = mapped_column(String(255), unique=True)   # identifiant Google (`sub`) relié
    locale: Mapped[str] = mapped_column(String(2), default="fr", server_default="fr")
    username: Mapped[str] = mapped_column(String(24), unique=True)          # minuscules, voir clipfactory/usernames.py
    display_name: Mapped[str | None] = mapped_column(String(50), default=None)
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # None : adresse à confirmer
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # CGU/CGV acceptées (inscription)
    terms_version: Mapped[str | None] = mapped_column(String(20))                         # version de config/legal.yaml
    notify_clips_ready: Mapped[bool] = mapped_column(default=True, server_default="true")  # e-mail « clips prêts »
    unlimited: Mapped[bool] = mapped_column(default=False, server_default="false")   # bêta : aucun débit, tout est tracé
    seen_release: Mapped[str | None] = mapped_column(String(20))   # dernière note de version vue (config/changelog.yaml)
    # écarté des indicateurs de pilotage (`clip stats`) : comptes du banc, comptes de test de l'administrateur
    exclude_from_stats: Mapped[bool] = mapped_column(default=False, server_default="false")
    # provenance à l'inscription (clipfactory/traffic.py) : utm_source ou site d'origine, et utm_campaign
    signup_source: Mapped[str | None] = mapped_column(String(60))
    signup_campaign: Mapped[str | None] = mapped_column(String(80))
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


class EmailToken(Base):
    """Jeton d'un lien envoyé par e-mail (confirmation d'adresse, mot de passe oublié) : seul son SHA-256 est gardé."""
    __tablename__ = "email_token"
    __table_args__ = (Index("ix_email_token_user_purpose", "user_id", "purpose"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    purpose: Mapped[str] = mapped_column(String(10))                 # verify | reset
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now_col()
    user: Mapped[AppUser] = relationship()


class EmailOutbox(Base):
    """E-mail à envoyer, écrit dans la transaction qui le décide ; envoyé par le worker io (clipfactory/mailer.py)."""
    __tablename__ = "email_outbox"
    __table_args__ = (Index("ix_email_outbox_pending", "sent_at", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    to_email: Mapped[str] = mapped_column(Text)
    template: Mapped[str] = mapped_column(String(40))
    locale: Mapped[str] = mapped_column(String(2))
    context: Mapped[dict[str, Any]] = mapped_column(default=dict)    # vidé après un envoi réel (liens secrets)
    created_at: Mapped[datetime] = _now_col()
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # recul entre deux essais
    error: Mapped[str | None] = mapped_column(Text)


class RateHit(Base):
    """Une action comptée par une limite de débit (clipfactory/ratelimit.py) ; purgée après un jour."""
    __tablename__ = "rate_hit"
    __table_args__ = (Index("ix_rate_hit_bucket_key_at", "bucket", "key", "at"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    bucket: Mapped[str] = mapped_column(String(30))
    key: Mapped[str] = mapped_column(Text)                           # adresse IP, « u<id> » ou e-mail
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


class AgentRun(Base):
    """Une passe de l'agent du compte Clipy.fr : ses vidéos portent `agent_run_id` et ne passent que par le PC."""
    __tablename__ = "agent_run"
    id: Mapped[int] = mapped_column(primary_key=True)
    state: Mapped[str] = mapped_column(String(20), default="analyzing")   # analyzing | scheduling | done | failed
    started_at: Mapped[datetime] = _now_col()
    deadline_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # aucune : arrêt à la main
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dry_run: Mapped[bool] = mapped_column(default=False, server_default="false")
    summary: Mapped[dict | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(Text)


class AgentVod(Base):
    """Rediffusion suivie par l'agent, analysée par tranches d'une passe à l'autre : `cursor_s` = analysée jusque-là
    (dans le passage du jeu `span_start_s`–`span_end_s`), `chunk_video_id` = tranche en cours."""
    __tablename__ = "agent_vod"
    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str] = mapped_column(Text, unique=True)
    streamer: Mapped[str] = mapped_column(String(64))
    lang: Mapped[str] = mapped_column(String(8))
    title: Mapped[str | None] = mapped_column(Text)
    duration_s: Mapped[float]
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    span_start_s: Mapped[float]
    span_end_s: Mapped[float]
    cursor_s: Mapped[float]
    done: Mapped[bool] = mapped_column(default=False, server_default="false")
    failures: Mapped[int] = mapped_column(default=0, server_default="0")   # échecs de suite de la tranche au curseur
    abandoned: Mapped[str | None] = mapped_column(Text)   # raison de l'abandon (vidéo inaccessible, trop ancienne)
    chunk_video_id: Mapped[int | None] = mapped_column(ForeignKey("video.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())


class Video(Base):
    __tablename__ = "video"
    # NULLS NOT DISTINCT est exclu : sha256 est NULL pour toutes les vidéos pas encore ingérées d'un compte (elles
    # entreraient en conflit). Les vidéos sans propriétaire (administration) ne sont donc pas protégées par la base ;
    # l'ingestion fait le contrôle de doublon dans le code pour tous.
    __table_args__ = (UniqueConstraint("owner_id", "sha256", name="uq_video_owner_sha256"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str | None] = mapped_column(Text)
    source_path: Mapped[str | None] = mapped_column(Text)
    sha256: Mapped[str | None] = mapped_column(String(64))   # unique par compte (uq_video_owner_sha256)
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
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # « clips prêts » traité (une fois)
    # plage demandée à l'ajout (secondes de la vidéo d'origine) ; None/None : vidéo entière
    range_start_s: Mapped[float | None]
    range_end_s: Mapped[float | None]
    credits_reserved: Mapped[int] = mapped_column(default=0, server_default="0")   # clips réservés (1 par clip)
    minutes_reserved: Mapped[int] = mapped_column(default=0, server_default="0")   # minutes d'analyse réservées
    # écran de choix : une vidéo longue (parente) est pré-analysée ; chaque moment choisi devient une vidéo enfant
    # (passage = moment ± marge, un clip attendu)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("video.id", ondelete="SET NULL"), index=True)
    passage: Mapped[bool] = mapped_column(default=False, server_default="false")
    focus_start_s: Mapped[float | None]                   # passage : moment détecté (secondes de la vidéo d'origine)
    focus_end_s: Mapped[float | None]
    preanalysis_s: Mapped[int | None]                     # secondes pré-analysées (durée de la plage)
    preanalysis_credits: Mapped[int] = mapped_column(default=0, server_default="0")   # ancien modèle : plus écrit
    # type de vidéo (scoring.KINDS : gaming, discussion, podcast, vlog), choisi à l'ajout ou deviné ; règle la notation
    # des moments. None : vidéo antérieure, notée comme une discussion
    kind: Mapped[str | None] = mapped_column(String(20))
    # vidéo gaming, lecture des kills : {"game", "player", "status" (ok, unknown_game, no_player, error), "category"}
    # (moments/kills.py) ; None : pas de lecture (autre type, ou vidéo antérieure)
    game: Mapped[dict | None] = mapped_column(JSONB)
    # passe de l'agent du compte Clipy.fr : la vidéo (et ses passages) ne sont traités que par le PC
    agent_run_id: Mapped[int | None] = mapped_column(ForeignKey("agent_run.id", ondelete="SET NULL"), index=True)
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
    algo: Mapped[str | None] = mapped_column(String(80))   # version de l'algorithme qui l'a proposé (pilotage)
    # proposition de l'écran de choix (temps dans la vidéo d'origine) : raisons et pré-cochage
    proposal: Mapped[bool] = mapped_column(default=False, server_default="false")
    sources: Mapped[list[dict]] = mapped_column(JSONB, default=list, server_default="[]")
    prechecked: Mapped[bool] = mapped_column(default=False, server_default="false")
    # grille de la note (scoring.Criteria) : {"kind", "criteria": {critère: 0–10}, "badges": [critères forts]} ;
    # None : moment noté avant la grille (note brute du cerveau)
    criteria: Mapped[dict | None] = mapped_column(JSONB)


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
    render_count: Mapped[int] = mapped_column(default=0, server_default="0")   # rendus demandés depuis l'éditeur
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
    thumb_path: Mapped[str | None] = mapped_column(Text)  # miniature de ce rendu (clé datée : périmée au rendu suivant)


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
    # avancement réel de l'étape en cours (E3) : {"step", "pct", "at"} ; vidé au début et à la fin de la tâche
    progress: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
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


class CreditEntry(Base):
    """Registre des soldes (clips et minutes d'analyse), en ajout seul : jamais modifié ni supprimé (sauf suppression
    du compte)."""
    __tablename__ = "credit_entry"
    __table_args__ = (Index("ix_credit_entry_user", "user_id", "id"), Index("ix_credit_entry_video", "video_id"))
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    delta: Mapped[int]
    unit: Mapped[str] = mapped_column(String(10), default=CreditUnit.CLIPS, server_default=CreditUnit.CLIPS)
    pool: Mapped[str] = mapped_column(String(10))
    kind: Mapped[str] = mapped_column(String(20))
    video_id: Mapped[int | None]   # sans clé étrangère : l'historique survit à la suppression d'une vidéo
    stripe_ref: Mapped[str | None] = mapped_column(String(255), unique=True)   # facture, session Checkout…
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now_col()


class CreditBalance(Base):
    """Soldes d'un compte, tenus dans la même transaction que le registre (égaux à sa somme par unité et pool) :
    clips (`monthly`, `pack`) et minutes d'analyse (`minutes_monthly`, `minutes_pack`)."""
    __tablename__ = "credit_balance"
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"), primary_key=True)
    monthly: Mapped[int] = mapped_column(default=0, server_default="0")
    pack: Mapped[int] = mapped_column(default=0, server_default="0")
    minutes_monthly: Mapped[int] = mapped_column(default=0, server_default="0")
    minutes_pack: Mapped[int] = mapped_column(default=0, server_default="0")


class Subscription(Base):
    """Client et abonnement Stripe d'un compte. `plan`/`status` nuls : client créé, pas encore abonné."""
    __tablename__ = "subscription"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"), unique=True)
    stripe_customer_id: Mapped[str] = mapped_column(String(255), unique=True)
    stripe_subscription_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    plan: Mapped[str | None] = mapped_column(String(20))            # decouverte | clippeur | pro
    status: Mapped[str | None] = mapped_column(String(20))          # active | past_due | canceled
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    pending_plan: Mapped[str | None] = mapped_column(String(20))    # formule inférieure prévue en fin de période
    cancel_at_period_end: Mapped[bool] = mapped_column(default=False, server_default="false")
    low_credits_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))   # « crédits bas » envoyé
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())


class StripeEvent(Base):
    """Événement Stripe déjà traité (un webhook reçu deux fois n'a d'effet qu'une fois)."""
    __tablename__ = "stripe_event"
    id: Mapped[str] = mapped_column(String(255), primary_key=True)
    type: Mapped[str] = mapped_column(String(100))
    received_at: Mapped[datetime] = _now_col()


class UsageCost(Base):
    """Coût d'une tâche terminée (durée, GPU réel ou estimé, cerveau).
    Sans clés étrangères : historique conservé."""
    __tablename__ = "usage_cost"
    __table_args__ = (Index("ix_usage_cost_user", "user_id"), Index("ix_usage_cost_video", "video_id"))
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int | None]
    user_id: Mapped[int | None]
    video_id: Mapped[int | None]
    clip_id: Mapped[int | None]
    kind: Mapped[str] = mapped_column(String(20))
    duration_ms: Mapped[int]
    worker: Mapped[str] = mapped_column(String(20), default="local")
    gpu_eur: Mapped[float] = mapped_column(default=0.0)
    billed_ms: Mapped[int | None]   # RunPod : executionTime facturé (ms) ; None sur le PC
    brain_model: Mapped[str | None] = mapped_column(String(60))
    brain_input_tokens: Mapped[int] = mapped_column(default=0)
    brain_output_tokens: Mapped[int] = mapped_column(default=0)
    brain_eur: Mapped[float] = mapped_column(default=0.0)
    created_at: Mapped[datetime] = _now_col()


class AppSetting(Base):
    """Réglage modifiable à chaud (`clip gpu mode`) : prime sur la valeur initiale de l'environnement."""
    __tablename__ = "app_setting"
    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())


class GpuWorker(Base):
    """Worker GPU distant vu par l'API des workers (dernier signe de vie) : décide de la bascule du mode hybride."""
    __tablename__ = "gpu_worker"
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))             # local (PC) | runpod
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class GpuJob(Base):
    """Tâche envoyée à RunPod et pas encore revenue ; suivie par le répartiteur, même après un redémarrage."""
    __tablename__ = "gpu_job"
    task_id: Mapped[int] = mapped_column(ForeignKey("task.id", ondelete="CASCADE"), primary_key=True)
    attempts: Mapped[int]
    kind: Mapped[str] = mapped_column(String(20))
    runpod_id: Mapped[str] = mapped_column(String(100))
    submitted_at: Mapped[datetime] = _now_col()


class RunpodBillingDay(Base):
    """Facture RunPod d'un jour (UTC) du point d'accès, relue chaque heure : rapprochement avec la somme des tâches."""
    __tablename__ = "runpod_billing_day"
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    amount_usd: Mapped[float]
    amount_eur: Mapped[float]
    billed_ms: Mapped[int] = mapped_column(BigInteger)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FeedbackEvent(Base):
    """Journal des actions des utilisateurs sur les moments proposés et les clips (pilotage du choix des clips) :
    ajout seul, effacé avec le compte, purgé après 24 mois."""
    __tablename__ = "feedback_event"
    __table_args__ = (Index("ix_feedback_kind_at", "kind", "at"), Index("ix_feedback_user", "user_id"),
                      Index("ix_feedback_clip", "clip_id", "kind"), Index("ix_feedback_moment", "moment_id"),
                      Index("ix_feedback_video", "video_id"), Index("ix_feedback_at", "at"))
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[datetime] = _now_col()
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"))
    video_id: Mapped[int | None] = mapped_column(ForeignKey("video.id", ondelete="SET NULL"))
    clip_id: Mapped[int | None] = mapped_column(ForeignKey("clip.id", ondelete="SET NULL"))
    moment_id: Mapped[int | None] = mapped_column(ForeignKey("moment.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(30))
    data: Mapped[dict[str, Any]] = mapped_column(default=dict)
    algo: Mapped[str | None] = mapped_column(String(80))


class Affiliate(Base):
    """Affilié créé par l'administrateur : son lien `?ref=<slug>`, son code promo Stripe, sa commission."""
    __tablename__ = "affiliate"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"), unique=True)
    slug: Mapped[str] = mapped_column(String(40), unique=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)              # code promo saisi au paiement
    stripe_coupon_id: Mapped[str | None] = mapped_column(String(255))
    stripe_promotion_code_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    rate: Mapped[int] = mapped_column(default=25)                           # % de chaque paiement du client
    months: Mapped[int | None] = mapped_column(default=12)                  # None : à vie
    discount_percent: Mapped[int] = mapped_column(default=20)
    discount_months: Mapped[int] = mapped_column(default=1)
    payout_mode: Mapped[str] = mapped_column(String(10), default="auto")    # auto (Stripe Connect) | manual
    stripe_account_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    status: Mapped[str] = mapped_column(String(10), default="active")       # active | paused
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now_col()
    user: Mapped[AppUser] = relationship()


class Referral(Base):
    """Client rattaché à un affilié (au plus un) ; commissions jusqu'à `commission_until` (fixée au premier
    paiement commissionné ; None ensuite : à vie)."""
    __tablename__ = "referral"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"), unique=True)
    affiliate_id: Mapped[int] = mapped_column(ForeignKey("affiliate.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String(10))                         # link | code | manual
    first_paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now_col()


class Commission(Base):
    """Commission sur une facture payée (`sale`) ou reprise après remboursement d'une commission déjà versée
    (`refund`, montant négatif). Payable à `available_at` ; versée quand `payout_id` est posé."""
    __tablename__ = "commission"
    __table_args__ = (UniqueConstraint("stripe_invoice_id", "kind", "seq", name="uq_commission_invoice"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    affiliate_id: Mapped[int] = mapped_column(ForeignKey("affiliate.id", ondelete="CASCADE"), index=True)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("app_user.id", ondelete="SET NULL"))
    stripe_invoice_id: Mapped[str] = mapped_column(String(255))
    kind: Mapped[str] = mapped_column(String(10), default="sale")           # sale | refund
    seq: Mapped[int] = mapped_column(default=0)                             # n-ième reprise d'une même facture
    base_cents: Mapped[int]                                                 # montant encaissé (non remboursé)
    amount_cents: Mapped[int]
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    payout_id: Mapped[int | None] = mapped_column(ForeignKey("payout.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = _now_col()


class Payout(Base):
    """Versement à un affilié : virement Stripe Connect (`auto`) ou virement de l'administrateur (`manual`)."""
    __tablename__ = "payout"
    id: Mapped[int] = mapped_column(primary_key=True)
    affiliate_id: Mapped[int] = mapped_column(ForeignKey("affiliate.id", ondelete="CASCADE"), index=True)
    mode: Mapped[str] = mapped_column(String(10))
    amount_cents: Mapped[int]
    stripe_transfer_id: Mapped[str | None] = mapped_column(String(255), unique=True)
    reference: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now_col()


class AffiliateClick(Base):
    """Clics sur le lien d'un affilié, comptés par jour (aucune adresse IP gardée)."""
    __tablename__ = "affiliate_click"
    affiliate_id: Mapped[int] = mapped_column(ForeignKey("affiliate.id", ondelete="CASCADE"), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    count: Mapped[int] = mapped_column(default=0)


class Visit(Base):
    """Visiteur d'un jour (clipfactory/traffic.py) : empreinte salée du jour, sans adresse IP ni cookie ; source,
    campagne et page d'arrivée de sa première page du jour."""
    __tablename__ = "visit"
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    visitor: Mapped[str] = mapped_column(String(32), primary_key=True)
    source: Mapped[str] = mapped_column(String(60))
    campaign: Mapped[str | None] = mapped_column(String(80))
    landing: Mapped[str] = mapped_column(String(200))
    country: Mapped[str | None] = mapped_column(String(2))
    pages: Mapped[int] = mapped_column(default=1)


class SocialAccount(Base):
    """Compte d'un réseau social relié à un compte du site (TikTok : open_id) ; jetons chiffrés (clipfactory/secretbox.py).
    Un compte par réseau pour l'instant : retirer la contrainte unique pour en relier plusieurs."""
    __tablename__ = "social_account"
    __table_args__ = (UniqueConstraint("user_id", "platform"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"), index=True)
    platform: Mapped[str] = mapped_column(String(20))
    external_id: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(100), default="")
    avatar: Mapped[str | None] = mapped_column(Text)        # adresse data: (images de TikTok bloquées par la CSP)
    access_token: Mapped[str] = mapped_column(Text)
    refresh_token: Mapped[str] = mapped_column(Text)
    access_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    refresh_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    scopes: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="ok")   # ok | reconnect
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())


class SocialPost(Base):
    """Publication d'un clip sur un réseau social, tout de suite ou programmée (clipfactory/social.py) : hors de la
    file `task`, une publication programmée ne bloque pas les déploiements."""
    __tablename__ = "social_post"
    __table_args__ = (Index("ix_social_post_due", "state", "scheduled_at"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("app_user.id", ondelete="CASCADE"), index=True)
    clip_id: Mapped[int] = mapped_column(ForeignKey("clip.id", ondelete="CASCADE"), index=True)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("social_account.id", ondelete="SET NULL"))
    platform: Mapped[str] = mapped_column(String(20), default="tiktok")
    mode: Mapped[str] = mapped_column(String(10))                  # direct | draft
    caption: Mapped[str] = mapped_column(Text, default="")
    privacy: Mapped[str | None] = mapped_column(String(30))        # direct seulement
    allow_comment: Mapped[bool] = mapped_column(default=False)
    allow_duet: Mapped[bool] = mapped_column(default=False)
    allow_stitch: Mapped[bool] = mapped_column(default=False)
    brand_organic: Mapped[bool] = mapped_column(default=False)     # « Ta marque »
    brand_content: Mapped[bool] = mapped_column(default=False)     # « Contenu de marque » (partenariat)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    scheduled: Mapped[bool] = mapped_column(default=False)         # programmée par l'utilisateur (e-mail si échec)
    # scheduled | sending | processing | published | inbox | failed | cancelled
    state: Mapped[str] = mapped_column(String(20), default="scheduled")
    attempts: Mapped[int] = mapped_column(default=0)
    publish_id: Mapped[str | None] = mapped_column(String(64))
    post_id: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(Text)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processing_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now_col()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())
