# Usine à clips — plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal :** construire l'usine à clips. Une vidéo longue (URL ou fichier) entre avec un profil ; en sortent des clips 9:16 sous-titrés, prêts à valider, avec leurs métadonnées pour TikTok, YouTube Shorts et Instagram Reels.

**Architecture :**
- PostgreSQL sert à la fois de base de données et de file d'attente.
- Deux workers, l'un GPU et l'autre léger, exécutent le pipeline en 8 étapes indépendantes. Chaque étape enregistre son résultat et peut être relancée seule.
- Une API FastAPI et une ligne de commande Typer servent d'entrée.
- Le choix des moments et l'écriture des métadonnées passent par un « cerveau » interchangeable : `claude -p` avec l'abonnement, ou l'API Anthropic.

**Tech Stack :** Python 3.12, SQLAlchemy 2, Alembic, PostgreSQL 16, FastAPI, Typer, httpx, Pydantic 2, faster-whisper, OpenCV (YuNet), Ultralytics YOLO (torch cu128), RapidOCR, ffmpeg/libass, Docker Compose, pytest.

**Spec :** `docs/superpowers/specs/2026-09-30-usine-a-clips-design.md` (à lire avant de commencer : chaque tâche en découle).

**Référence :** le prototype jetable (archivé dans `prototype/` à la tâche 1) contient la logique déjà validée à l'œil, en particulier `prototype/src/render.py` et `prototype/experiments/track.py`. Le code de ce plan en reprend les algorithmes et les seuils.

## Global Constraints

- Python ≥ 3.12. Tout tourne dans Docker Compose : aucune commande Python sur l'hôte, tout passe par `docker compose run --rm test …` ou `test-gpu`.
- Image GPU basée sur `nvidia/cuda:12.8.0-cudnn-runtime-ubuntu24.04`, avec torch installé depuis `https://download.pytorch.org/whl/cu128`, requis par la RTX 5070 (Blackwell).
- Sortie vidéo : 1080×1920, cadence de la source, audio normalisé à −14 LUFS (`loudnorm=I=-14:TP=-1.5:LRA=11`), AAC 192 kb/s, `+faststart`.
- Les clips restent dans la langue de la vidéo, détectée automatiquement par Whisper.
- Secrets (`CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_API_KEY`) : uniquement dans `.env`, jamais dans git.
- `data/`, les vidéos (`*.mp4`) et les modèles (`*.pt`, `*.onnx`) ne vont jamais dans git (déjà couvert par `.gitignore`).
- L'abonnement Claude Code est réservé à l'automatisation personnelle. Proposer l'outil à des tiers impose `CF_BRAIN_BACKEND=anthropic_api`.
- Commits au format conventionnel `type(scope): description`, messages courts, **sans aucune attribution à Claude** (pas de `Co-Authored-By`, pas de lien). Ne jamais `git push`.
- Variables de configuration préfixées `CF_` (Pydantic Settings).
- Objectif de performance : une vidéo de 30 min donne des clips `to_review` en 15 min au plus de traitement sur la RTX 5070.

## Review Focus

Cinq cas que la spec implique sans que ses critères les testent explicitement :

1. **Vidéo sans parole exploitable** (musique seule, vidéo très courte) : aucun moment n'est trouvé. La vidéo doit finir en `no_clips`, pas en `failed`, et sans appeler le cerveau. Test : tâche 9, `test_select_without_words_gives_no_clips`.
2. **Transcription très longue** (podcast de 3 h) : elle dépasse ce qu'on peut raisonnablement envoyer en un appel. On la découpe en fenêtres de 40 min avec 2 min de recouvrement, et les doublons sont écartés. Tests : tâche 9, `test_chunk_segments_long_video` et `test_overlapping_duplicates_are_dropped`.
3. **Source qui n'est pas en 1920×1080** (720p, 4K, vidéo déjà verticale) : les recadrages doivent utiliser la vraie taille et sortir exactement 1080×1920. Test : tâche 17, `test_compose_any_source_size`.
4. **Même vidéo soumise deux fois**, par URL (variantes d'une même URL YouTube) ou par fichier identique : on renvoie la vidéo existante au lieu de la retraiter. Tests : tâche 7, `test_duplicate_file_is_marked`, et tâche 20, `test_submit_same_url_returns_existing`.
5. **Bornes absurdes renvoyées par le cerveau** (fin avant début, au-delà de la vidéo, sans mot correspondant) : le moment est écarté avec une raison, et les autres moments sont gardés. Test : tâche 9, `test_invalid_bounds_are_rejected_not_fatal`.

---

## Structure des fichiers

```
pyproject.toml                    dépendances, point d'entrée `clip`, config pytest
alembic.ini                       config Alembic
.env.example                      variables à copier dans .env
compose.yaml                      db, api, worker-io, worker-gpu, test, test-gpu
docker/app.Dockerfile             image légère : api, worker-io, tests
docker/gpu.Dockerfile             image GPU : worker-gpu, tests gpu
docker/initdb/01-test-db.sql      crée la base de test
config/platforms.yaml             limites des plateformes
config/templates/classic.yaml     modèle de style par défaut
config/profiles/default.yaml      profil par défaut
config/framing.yaml               seuils de cadrage (optionnel, surcharge les défauts)
prompts/select/v1.md              prompt de sélection des moments
prompts/metadata/v1.md            prompt des métadonnées
clipfactory/
  settings.py                     Settings (CF_*), get_settings()
  errors.py                       PermanentError, QuotaExceeded, BrainError
  storage.py                      chemins et écriture atomique
  media.py                        probe, read_audio, iter_frames, read_frames
  config.py                       schémas YAML, chargement, synchronisation en base
  queue.py                        enqueue, claim, heartbeat, complete, fail, wait_quota
  db/models.py                    tables SQLAlchemy + énumérations
  db/session.py                   moteur et sessions
  migrations/                     Alembic
  brain/base.py                   Brain (protocole), BrainResult
  brain/claude_code.py            ClaudeCodeBrain (claude -p)
  brain/anthropic_api.py          AnthropicApiBrain
  brain/factory.py                get_brain(settings)
  brain/service.py                call_brain : débit maximum + journal brain_call
  brain/prompts.py                load_prompt(stage, version)
  pipeline/graph.py               enchaînement des étapes, état des vidéos
  pipeline/registry.py            handlers_for(role)
  pipeline/words.py               Word, merge_fragments, words_between, load_transcript
  pipeline/ingest.py              étape ingest
  pipeline/transcribe.py          étape transcribe
  pipeline/select.py              étape select
  pipeline/metadata.py            étape metadata
  pipeline/refine.py              étape refine
  pipeline/analyze/cuts.py        détection des coupes
  pipeline/analyze/detect.py      Detector : YOLO + YuNet
  pipeline/analyze/tracking.py    pistes et trajectoire de caméra
  pipeline/analyze/layout.py      cadrage image par image
  pipeline/analyze/textzones.py   textes incrustés (OCR)
  pipeline/analyze/screens.py     zone utile des captures d'écran
  pipeline/analyze/plan.py        ShotPlan, ClipPlan, build_plan
  pipeline/analyze/handler.py     étape analyze
  pipeline/render/subtitles.py    sous-titres ASS
  pipeline/render/frame.py        composition d'une image 1080×1920
  pipeline/render/encode.py       décodage → composition → encodage ffmpeg
  pipeline/render/handler.py      étape render
  pipeline/qa.py                  étape qa
  pipeline/cleanup.py             étape cleanup + planification quotidienne
  workers/run.py                  boucle des workers
  api/schemas.py                  modèles de requête et de réponse
  api/app.py                      routes FastAPI
  cli.py                          commande `clip`
tests/                            miroir des modules, plus conftest.py et helpers.py
```

---

### Task 1 : Socle du projet (archivage du prototype, paquet, réglages, stockage, images Docker)

**Files :**
- Move : `src/`, `experiments/`, `Dockerfile`, `compose.yaml` → `prototype/`
- Create : `pyproject.toml`, `docker/app.Dockerfile`, `docker/gpu.Dockerfile`, `docker/initdb/01-test-db.sql`, `compose.yaml`, `clipfactory/__init__.py`, `clipfactory/settings.py`, `clipfactory/errors.py`, `clipfactory/storage.py`, `tests/__init__.py`, `tests/test_settings.py`, `tests/test_storage.py`

**Interfaces :**
- Produces :
  - `Settings` (champs ci-dessous), `get_settings() -> Settings` (mise en cache ; `get_settings.cache_clear()` pour les tests) ;
  - `video_dir(video_id: int) -> Path`, `clip_dir(video_id: int, clip_id: int) -> Path` ;
  - `atomic_path(dest: Path) -> ContextManager[Path]`, `atomic_write_text(dest: Path, text: str) -> None` ;
  - `PermanentError`, `QuotaExceeded(until: datetime, message: str = "")` (attribut `.until`), `BrainError`.

- [ ] **Step 1 : Archiver le prototype**

```bash
cd /home/elies/projets/clipping
mkdir -p prototype
git mv -k src experiments Dockerfile compose.yaml prototype/ 2>/dev/null || mv src experiments Dockerfile compose.yaml prototype/
git add prototype
git commit -m "chore(prototype): archive du prototype comme référence"
```

- [ ] **Step 2 : Écrire `pyproject.toml`**

```toml
[build-system]
requires = ["setuptools>=69"]
build-backend = "setuptools.build_meta"

[project]
name = "clipfactory"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = [
  "sqlalchemy>=2.0",
  "psycopg[binary]>=3.2",
  "alembic>=1.13",
  "fastapi>=0.115",
  "uvicorn[standard]>=0.30",
  "pydantic>=2.8",
  "pydantic-settings>=2.4",
  "pyyaml>=6",
  "typer>=0.12",
  "httpx>=0.27",
  "numpy>=1.26",
  "opencv-python-headless>=4.10",
  "pillow>=10",
  "anthropic>=0.40",
  "yt-dlp[default]>=2025.1.1",
]

[project.optional-dependencies]
gpu = ["faster-whisper>=1.1", "ultralytics>=8.3", "rapidocr_onnxruntime>=1.3"]
dev = ["pytest>=8", "pytest-timeout>=2.3"]

[project.scripts]
clip = "clipfactory.cli:app"

[tool.setuptools.packages.find]
include = ["clipfactory*"]

[tool.pytest.ini_options]
testpaths = ["tests"]
markers = [
  "gpu: nécessite l'image GPU et les modèles",
]
addopts = "-m 'not gpu' --timeout=300"
```

- [ ] **Step 3 : Écrire les images Docker**

`docker/app.Dockerfile` :

```dockerfile
FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg fonts-montserrat fonts-dejavu-core fontconfig curl unzip ca-certificates \
      libgl1 libglib2.0-0 nodejs npm \
    && rm -rf /var/lib/apt/lists/*
# yt-dlp a besoin d'un runtime JS pour YouTube
RUN curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh -s -- -y
# Cerveau par défaut : Claude Code en mode non interactif
RUN npm install -g @anthropic-ai/claude-code
WORKDIR /app
COPY pyproject.toml ./
COPY clipfactory ./clipfactory
RUN pip install -e ".[dev]"
```

`docker/gpu.Dockerfile` :

```dockerfile
FROM nvidia/cuda:12.8.0-cudnn-runtime-ubuntu24.04
ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-venv ffmpeg fonts-montserrat fonts-dejavu-core fontconfig \
      libgl1 libglib2.0-0 curl unzip ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh -s -- -y
RUN python3 -m venv /venv
ENV PATH=/venv/bin:$PATH YOLO_CONFIG_DIR=/tmp/Ultralytics
# torch cu128 d'abord : requis par les GPU Blackwell (RTX 50xx)
RUN pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
WORKDIR /app
COPY pyproject.toml ./
COPY clipfactory ./clipfactory
RUN pip install -e ".[gpu,dev]"
```

`docker/initdb/01-test-db.sql` :

```sql
CREATE DATABASE clip_test;
```

`compose.yaml` (version initiale, complétée à la tâche 22) :

```yaml
services:
  db:
    image: postgres:16
    environment:
      POSTGRES_USER: clip
      POSTGRES_PASSWORD: clip
      POSTGRES_DB: clip
    volumes:
      - pgdata:/var/lib/postgresql/data
      - ./docker/initdb:/docker-entrypoint-initdb.d
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U clip"]
      interval: 5s
      retries: 10

  test:
    build: {context: ., dockerfile: docker/app.Dockerfile}
    profiles: ["tools"]
    environment:
      CF_DATABASE_URL: postgresql+psycopg://clip:clip@db:5432/clip_test
      CF_TEST_DATABASE_URL: postgresql+psycopg://clip:clip@db:5432/clip_test
      CF_DATA_DIR: /app/data
    volumes: ["./:/app"]
    depends_on: {db: {condition: service_healthy}}

  test-gpu:
    build: {context: ., dockerfile: docker/gpu.Dockerfile}
    profiles: ["tools"]
    environment:
      CF_DATABASE_URL: postgresql+psycopg://clip:clip@db:5432/clip_test
      CF_TEST_DATABASE_URL: postgresql+psycopg://clip:clip@db:5432/clip_test
      CF_DATA_DIR: /app/data
      NVIDIA_DRIVER_CAPABILITIES: compute,video,utility
    volumes: ["./:/app", "model-cache:/root/.cache"]
    depends_on: {db: {condition: service_healthy}}
    deploy:
      resources:
        reservations:
          devices: [{driver: nvidia, count: all, capabilities: [gpu]}]

volumes:
  pgdata: {}
  model-cache: {}
```

`clipfactory/__init__.py` et `tests/__init__.py` : fichiers vides.

- [ ] **Step 4 : Écrire les tests qui échouent**

`tests/test_settings.py` :

```python
from pathlib import Path

from clipfactory.settings import Settings, get_settings


def test_settings_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("CF_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CF_BRAIN_BACKEND", "anthropic_api")
    s = Settings()
    assert s.data_dir == tmp_path
    assert s.brain_backend == "anthropic_api"


def test_defaults():
    s = Settings(_env_file=None)
    assert s.whisper_model == "large-v3"
    assert s.encoder == "x264"
    assert s.retention_days == 30
    assert s.lease_seconds == 600
    assert s.config_dir == Path("/app/config")


def test_get_settings_is_cached():
    get_settings.cache_clear()
    assert get_settings() is get_settings()
```

`tests/test_storage.py` :

```python
import pytest

from clipfactory.settings import get_settings
from clipfactory.storage import atomic_path, atomic_write_text, clip_dir, video_dir


@pytest.fixture(autouse=True)
def data_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("CF_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


def test_paths(data_dir):
    assert video_dir(7) == data_dir / "videos" / "7"
    assert clip_dir(7, 3) == data_dir / "videos" / "7" / "clips" / "3"


def test_atomic_write_replaces_on_success(data_dir):
    dest = data_dir / "a" / "b.json"
    atomic_write_text(dest, "one")
    atomic_write_text(dest, "two")
    assert dest.read_text() == "two"
    assert [p.name for p in dest.parent.iterdir()] == ["b.json"]


def test_atomic_path_leaves_nothing_on_error(data_dir):
    dest = data_dir / "c.mp4"
    with pytest.raises(RuntimeError):
        with atomic_path(dest) as tmp:
            assert tmp.suffix == ".mp4"  # ffmpeg déduit le format du suffixe
            tmp.write_bytes(b"partial")
            raise RuntimeError("boom")
    assert not dest.exists()
    assert list(data_dir.iterdir()) == []
```

- [ ] **Step 5 : Vérifier que les tests échouent**

Run : `docker compose build test && docker compose run --rm test pytest tests/test_settings.py tests/test_storage.py -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.settings'`

- [ ] **Step 6 : Implémenter**

`clipfactory/settings.py` :

```python
"""Réglages de l'usine, lus dans l'environnement (préfixe CF_) et dans .env."""
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CF_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://clip:clip@db:5432/clip"
    data_dir: Path = Path("/app/data")
    config_dir: Path = Path("/app/config")
    prompts_dir: Path = Path("/app/prompts")
    api_url: str = "http://localhost:8000"

    brain_backend: Literal["claude_code", "anthropic_api"] = "claude_code"
    brain_model: str = "claude-opus-5-5"
    brain_max_calls_per_hour: int = 30
    brain_timeout_s: int = 900

    whisper_model: str = "large-v3"
    encoder: Literal["x264", "nvenc"] = "x264"
    retention_days: int = 30
    lease_seconds: int = 600
    io_concurrency: int = 4
    poll_interval_s: float = 2.0


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
```

`clipfactory/errors.py` :

```python
"""Erreurs qui pilotent la file d'attente : réessayer, abandonner, ou attendre le quota."""
from datetime import datetime


class PermanentError(Exception):
    """Ne pas réessayer : vidéo privée, fichier illisible, réponse du cerveau invalide deux fois."""


class BrainError(Exception):
    """Erreur passagère du cerveau (réseau, délai dépassé, réponse inexploitable)."""


class QuotaExceeded(Exception):
    """Quota ou débit du cerveau atteint : la tâche attend jusqu'à `until`."""

    def __init__(self, until: datetime, message: str = ""):
        super().__init__(message or f"quota atteint jusqu'à {until.isoformat()}")
        self.until = until
```

`clipfactory/storage.py` :

```python
"""Rangement des fichiers sur disque et écriture atomique (jamais de résultat à moitié écrit)."""
import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from clipfactory.settings import get_settings


def video_dir(video_id: int) -> Path:
    return get_settings().data_dir / "videos" / str(video_id)


def clip_dir(video_id: int, clip_id: int) -> Path:
    return video_dir(video_id) / "clips" / str(clip_id)


@contextmanager
def atomic_path(dest: Path) -> Iterator[Path]:
    """Donne un chemin temporaire à côté de `dest`, renommé en `dest` seulement si le bloc réussit."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.stem}.{uuid.uuid4().hex}.tmp{dest.suffix}")
    try:
        yield tmp
        os.replace(tmp, dest)
    finally:
        if tmp.exists():
            tmp.unlink()


def atomic_write_text(dest: Path, text: str) -> None:
    with atomic_path(dest) as tmp:
        tmp.write_text(text, encoding="utf-8")
```

- [ ] **Step 7 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/test_settings.py tests/test_storage.py -q`
Expected : PASS (6 tests)

- [ ] **Step 8 : Vérifier que l'image GPU se construit**

Run : `docker compose build test-gpu && docker compose run --rm test-gpu python -c "import torch; print(torch.cuda.is_available())"`
Expected : dernière ligne `True`

- [ ] **Step 9 : Commit**

```bash
git add pyproject.toml docker compose.yaml clipfactory tests
git commit -m "build: socle du paquet clipfactory et images Docker"
```

---

### Task 2 : Modèle de données et migrations

**Files :**
- Create : `clipfactory/db/__init__.py` (vide), `clipfactory/db/models.py`, `clipfactory/db/session.py`, `alembic.ini`, `clipfactory/migrations/env.py`, `clipfactory/migrations/script.py.mako`, `clipfactory/migrations/versions/` (révision générée), `tests/conftest.py`, `tests/db/__init__.py` (vide), `tests/db/test_models.py`

**Interfaces :**
- Consumes : `get_settings()` (tâche 1).
- Produces :
  - `Base` et les tables `Template`, `Profile`, `Video`, `Moment`, `Clip`, `ClipMetadata`, `Render`, `Task`, `BrainCall` ;
  - les énumérations `TaskKind`, `TaskState`, `VideoState`, `ClipState` (des `StrEnum`, stockées en `String`), et `GPU_KINDS`, `IO_KINDS` ;
  - `get_engine()`, `session_factory() -> sessionmaker[Session]` ;
  - les fixtures de test `engine`, `session`, `sf`, `data_dir`, `profile`, `video`.

- [ ] **Step 1 : Écrire le test qui échoue**

`tests/conftest.py` :

```python
import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from clipfactory.settings import get_settings


@pytest.fixture(scope="session")
def engine():
    from clipfactory.db.models import Base

    url = os.environ.get("CF_TEST_DATABASE_URL")
    if not url:
        pytest.skip("CF_TEST_DATABASE_URL non défini")
    eng = create_engine(url)
    Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    yield eng
    Base.metadata.drop_all(eng)


@pytest.fixture
def sf(engine):
    """Fabrique de sessions sur une base vidée avant chaque test."""
    from clipfactory.db.models import Base

    names = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with engine.connect() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
        conn.commit()
    return sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
def session(sf):
    with sf() as s:
        yield s


@pytest.fixture
def data_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("CF_DATA_DIR", str(tmp_path))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()


@pytest.fixture
def profile(session):
    from clipfactory.db.models import Profile, Template

    tpl = Template(name="classic", config={})
    prof = Profile(name="default", template=tpl, platforms=["tiktok", "youtube", "instagram"], rules={})
    session.add(prof)
    session.commit()
    return prof


@pytest.fixture
def video(session, profile):
    from clipfactory.db.models import Video

    v = Video(url="https://www.youtube.com/watch?v=abc", profile_id=profile.id)
    session.add(v)
    session.commit()
    return v
```

`tests/db/test_models.py` :

```python
import pytest
from sqlalchemy.exc import IntegrityError

from clipfactory.db.models import (
    GPU_KINDS, IO_KINDS, Clip, ClipMetadata, ClipState, Moment, Task, TaskKind, TaskState, Video, VideoState,
)


def test_video_defaults(video):
    assert video.state == VideoState.QUEUED
    assert video.created_at is not None


def test_sha256_is_unique(session, profile):
    session.add_all([Video(sha256="x" * 64, profile_id=profile.id), Video(sha256="x" * 64, profile_id=profile.id)])
    with pytest.raises(IntegrityError):
        session.commit()


def test_clip_metadata_unique_per_platform(session, video):
    m = Moment(video_id=video.id, start_s=1, end_s=30, score=8, hook="h", reason="r", title_idea="t",
               flags=[], selected=True, prompt_version="select/v1")
    clip = Clip(video_id=video.id, moment=m, start_s=1, end_s=30)
    session.add(clip)
    session.flush()
    session.add_all([ClipMetadata(clip_id=clip.id, platform="tiktok", description="a", hashtags=[]),
                     ClipMetadata(clip_id=clip.id, platform="tiktok", description="b", hashtags=[])])
    with pytest.raises(IntegrityError):
        session.commit()


def test_task_defaults_and_kinds(session, video):
    t = Task(kind=TaskKind.INGEST, video_id=video.id)
    session.add(t)
    session.commit()
    assert t.state == TaskState.PENDING and t.attempts == 0 and t.payload == {}
    assert GPU_KINDS | IO_KINDS == set(TaskKind) and not GPU_KINDS & IO_KINDS
    assert TaskKind.RENDER in GPU_KINDS and TaskKind.SELECT in IO_KINDS


def test_clip_default_state(session, video):
    m = Moment(video_id=video.id, start_s=0, end_s=20, score=7, hook="", reason="", title_idea="",
               flags=[], selected=True, prompt_version="select/v1")
    c = Clip(video_id=video.id, moment=m, start_s=0, end_s=20)
    session.add(c)
    session.commit()
    assert c.state == ClipState.ANALYZING
```

- [ ] **Step 2 : Vérifier que le test échoue**

Run : `docker compose run --rm test pytest tests/db -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.db'`

- [ ] **Step 3 : Implémenter les modèles et la session**

`clipfactory/db/models.py` :

```python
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
    created_at: Mapped[datetime] = _now_col()
    profile: Mapped[Profile] = relationship()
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
    plan_path: Mapped[str | None] = mapped_column(Text)
    plan_version: Mapped[str | None] = mapped_column(String(40))
    qa_score: Mapped[float | None]
    qa_report: Mapped[dict[str, Any] | None]
    state: Mapped[str] = mapped_column(String(20), default=ClipState.ANALYZING)
    video: Mapped[Video] = relationship(back_populates="clips")
    moment: Mapped[Moment] = relationship()
    metadata_rows: Mapped[list["ClipMetadata"]] = relationship(order_by="ClipMetadata.platform")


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
    path: Mapped[str] = mapped_column(Text)
    duration_s: Mapped[float]
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = _now_col()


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
```

`clipfactory/db/session.py` :

```python
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from clipfactory.settings import get_settings


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True)


def session_factory() -> sessionmaker[Session]:
    return sessionmaker(get_engine(), expire_on_commit=False)
```

- [ ] **Step 4 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/db -q`
Expected : PASS (5 tests)

- [ ] **Step 5 : Mettre en place Alembic et générer la migration initiale**

`alembic.ini` :

```ini
[alembic]
script_location = clipfactory/migrations

[loggers]
keys = root
[handlers]
keys = console
[formatters]
keys = generic
[logger_root]
level = WARN
handlers = console
[handler_console]
class = StreamHandler
args = (sys.stderr,)
formatter = generic
[formatter_generic]
format = %(levelname)s %(name)s %(message)s
```

`clipfactory/migrations/env.py` :

```python
from alembic import context
from sqlalchemy import create_engine

from clipfactory.db.models import Base
from clipfactory.settings import get_settings

target_metadata = Base.metadata


def run_migrations_online() -> None:
    engine = create_engine(get_settings().database_url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
```

`clipfactory/migrations/script.py.mako` :

```mako
"""${message}

Revision ID: ${up_revision}
Revises: ${down_revision | comma,n}
"""
from alembic import op
import sqlalchemy as sa
${imports if imports else ""}

revision = ${repr(up_revision)}
down_revision = ${repr(down_revision)}
branch_labels = None
depends_on = None


def upgrade() -> None:
    ${upgrades if upgrades else "pass"}


def downgrade() -> None:
    ${downgrades if downgrades else "pass"}
```

Run :

```bash
mkdir -p clipfactory/migrations/versions
docker compose run --rm -e CF_DATABASE_URL=postgresql+psycopg://clip:clip@db:5432/clip test \
  alembic revision --autogenerate -m "initial"
docker compose run --rm -e CF_DATABASE_URL=postgresql+psycopg://clip:clip@db:5432/clip test alembic upgrade head
docker compose run --rm -e CF_DATABASE_URL=postgresql+psycopg://clip:clip@db:5432/clip test \
  alembic check
```

Expected : un fichier `clipfactory/migrations/versions/<id>_initial.py` créé ; `upgrade head` sans erreur ; `alembic check` affiche `No new upgrade operations detected.`

Ouvrir la révision générée et vérifier qu'elle crée bien les 9 tables. Les colonnes `ARRAY` doivent apparaître comme `postgresql.ARRAY(sa.String())`.

- [ ] **Step 6 : Commit**

```bash
git add alembic.ini clipfactory/db clipfactory/migrations tests/conftest.py tests/db
git commit -m "feat(db): modèle de données et migration initiale"
```

---

### Task 3 : Configuration YAML (plateformes, modèles de style, profils, cadrage)

**Files :**
- Create : `clipfactory/config.py`, `config/platforms.yaml`, `config/templates/classic.yaml`, `config/profiles/default.yaml`, `config/framing.yaml`, `tests/test_config.py`

**Interfaces :**
- Consumes : `Template`, `Profile` (tâche 2), `get_settings()`.
- Produces :
  - `Platform = Literal["tiktok", "youtube", "instagram"]` ;
  - `PlatformLimits(has_title: bool, max_title: int | None, max_description: int, max_hashtags: int, hashtags_in_description: bool)` ;
  - `TitleBar(enabled: bool, font: str, size: int, margin_v: int)` ;
  - `TemplateConfig(font, size, color, highlight, outline, shadow, y, margin_x, words_per_group, max_chars, uppercase, title_bar)` ;
  - `ProfileRules(min_duration_s, max_duration_s, min_score, max_clips, excluded_flags, required_hashtags, required_mentions, caption_suffix)` ;
  - `ProfileConfig(name, template, platforms, rules)` ;
  - `FramingParams` (tous les seuils de cadrage) ;
  - `ConfigError` ;
  - `load_platforms(dir) -> dict[str, PlatformLimits]`, `load_templates(dir) -> dict[str, TemplateConfig]`, `load_profiles(dir, templates) -> dict[str, ProfileConfig]`, `load_framing(dir) -> FramingParams` ;
  - `sync_to_db(session, config_dir) -> None` ;
  - `profile_config(session, profile_id) -> ProfileConfig` ;
  - la commande `python -m clipfactory.config sync`.

- [ ] **Step 1 : Écrire le test qui échoue**

`tests/test_config.py` :

```python
import pytest
import yaml

from clipfactory.config import (
    ConfigError, FramingParams, load_framing, load_platforms, load_profiles, load_templates, profile_config, sync_to_db,
)
from clipfactory.db.models import Profile, Template


def write(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.safe_dump(data), encoding="utf-8")


@pytest.fixture
def cfg(tmp_path):
    write(tmp_path / "platforms.yaml", {
        "tiktok": {"has_title": False, "max_title": None, "max_description": 4000, "max_hashtags": 5,
                   "hashtags_in_description": True},
        "youtube": {"has_title": True, "max_title": 100, "max_description": 5000, "max_hashtags": 3,
                    "hashtags_in_description": True},
        "instagram": {"has_title": False, "max_title": None, "max_description": 2200, "max_hashtags": 5,
                      "hashtags_in_description": True},
    })
    write(tmp_path / "templates" / "classic.yaml", {"font": "Montserrat Black", "size": 80})
    write(tmp_path / "profiles" / "default.yaml", {
        "template": "classic", "platforms": ["tiktok", "youtube"],
        "rules": {"min_score": 7, "max_clips": 5, "required_hashtags": ["#ad"]}})
    return tmp_path


def test_load_all(cfg):
    templates = load_templates(cfg)
    profiles = load_profiles(cfg, templates)
    assert load_platforms(cfg)["youtube"].max_title == 100
    assert templates["classic"].size == 80 and templates["classic"].words_per_group == 3
    assert profiles["default"].rules.max_clips == 5
    assert profiles["default"].rules.max_duration_s == 90  # valeur par défaut


def test_unknown_template_is_an_error(cfg):
    write(cfg / "profiles" / "bad.yaml", {"template": "nope", "platforms": ["tiktok"]})
    with pytest.raises(ConfigError, match="nope"):
        load_profiles(cfg, load_templates(cfg))


def test_unknown_platform_is_an_error(cfg):
    write(cfg / "profiles" / "bad.yaml", {"template": "classic", "platforms": ["myspace"]})
    with pytest.raises(ConfigError):
        load_profiles(cfg, load_templates(cfg))


def test_framing_defaults_and_override(cfg):
    assert load_framing(cfg) == FramingParams()
    write(cfg / "framing.yaml", {"dominance": 3.0})
    assert load_framing(cfg).dominance == 3.0


def test_sync_is_idempotent(session, cfg):
    sync_to_db(session, cfg)
    sync_to_db(session, cfg)
    session.commit()
    assert session.query(Template).count() == 1
    prof = session.query(Profile).one()
    assert prof.platforms == ["tiktok", "youtube"]
    assert profile_config(session, prof.id).rules.required_hashtags == ["#ad"]
```

- [ ] **Step 2 : Vérifier que le test échoue**

Run : `docker compose run --rm test pytest tests/test_config.py -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.config'`

- [ ] **Step 3 : Implémenter**

`clipfactory/config.py` :

```python
"""Configuration versionnée en YAML : limites des plateformes, modèles de style, profils, seuils de cadrage."""
import sys
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.db.models import Profile, Template

Platform = Literal["tiktok", "youtube", "instagram"]
PLATFORMS: tuple[str, ...] = ("tiktok", "youtube", "instagram")


class ConfigError(Exception):
    pass


class PlatformLimits(BaseModel):
    has_title: bool
    max_title: int | None
    max_description: int
    max_hashtags: int
    hashtags_in_description: bool


class TitleBar(BaseModel):
    enabled: bool = True
    font: str = "Montserrat ExtraBold"
    size: int = 50
    margin_v: int = 70


class TemplateConfig(BaseModel):
    font: str = "Montserrat Black"
    size: int = 80
    color: str = "#FFFFFF"
    highlight: str = "#FFD400"
    outline: int = 7
    shadow: int = 4
    y: int = 1380
    margin_x: int = 60
    words_per_group: int = 3
    max_chars: int = 18
    uppercase: bool = True
    title_bar: TitleBar = TitleBar()


class ProfileRules(BaseModel):
    min_duration_s: float = 20
    max_duration_s: float = 90
    min_score: float = 7
    max_clips: int = 8
    excluded_flags: list[str] = ["sponsor", "sensitive"]
    required_hashtags: list[str] = []
    required_mentions: list[str] = []
    caption_suffix: str = ""


class ProfileConfig(BaseModel):
    name: str
    template: str
    platforms: list[Platform]
    rules: ProfileRules = ProfileRules()


class FramingParams(BaseModel):
    """Seuils validés sur le prototype (spec §5.2 et §7)."""
    analysis_w: int = 640
    analysis_h: int = 360
    dead_zone: float = 0.035
    smooth_s: float = 0.35
    presence_window: int = 6
    dominance: float = 2.5
    dominance_exit: float = 1.6
    dominance_smooth_s: float = 1.5
    min_run_s: float = 0.8
    fit_ratio: float = 0.9
    min_presence: float = 0.3
    min_face_ratio: float = 0.3
    secondary_ratio: float = 0.35
    stack_face_frac: float = 0.28
    text_band: float = 0.62
    zoom_max_h: int = 800
    ocr_step: int = 5


def _read(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def load_platforms(config_dir: Path) -> dict[str, PlatformLimits]:
    raw = _read(config_dir / "platforms.yaml")
    return {name: PlatformLimits(**raw[name]) for name in PLATFORMS}


def load_templates(config_dir: Path) -> dict[str, TemplateConfig]:
    return {p.stem: TemplateConfig(**_read(p)) for p in sorted((config_dir / "templates").glob("*.yaml"))}


def load_profiles(config_dir: Path, templates: dict[str, TemplateConfig]) -> dict[str, ProfileConfig]:
    out = {}
    for p in sorted((config_dir / "profiles").glob("*.yaml")):
        try:
            prof = ProfileConfig(name=p.stem, **_read(p))
        except ValidationError as e:
            raise ConfigError(f"profil {p.name} invalide : {e}") from e
        if prof.template not in templates:
            raise ConfigError(f"profil {p.name} : modèle de style inconnu « {prof.template} »")
        out[prof.name] = prof
    return out


def load_framing(config_dir: Path) -> FramingParams:
    path = config_dir / "framing.yaml"
    return FramingParams(**_read(path)) if path.exists() else FramingParams()


def sync_to_db(s: Session, config_dir: Path) -> None:
    """Crée ou met à jour les modèles de style et les profils par leur nom (idempotent)."""
    templates = load_templates(config_dir)
    rows: dict[str, Template] = {}
    for name, cfg in templates.items():
        row = s.scalar(select(Template).where(Template.name == name)) or Template(name=name)
        row.config = cfg.model_dump()
        s.add(row)
        rows[name] = row
    s.flush()
    for name, prof in load_profiles(config_dir, templates).items():
        row = s.scalar(select(Profile).where(Profile.name == name)) or Profile(name=name)
        row.template_id = rows[prof.template].id
        row.platforms = list(prof.platforms)
        row.rules = prof.rules.model_dump()
        s.add(row)
    s.flush()


def profile_config(s: Session, profile_id: int) -> ProfileConfig:
    row = s.get(Profile, profile_id)
    return ProfileConfig(name=row.name, template=row.template.name, platforms=row.platforms,
                         rules=ProfileRules(**row.rules))


if __name__ == "__main__" and sys.argv[1:] == ["sync"]:
    from clipfactory.db.session import session_factory
    from clipfactory.settings import get_settings

    with session_factory()() as session:
        sync_to_db(session, get_settings().config_dir)
        session.commit()
    print("config synchronisée")
```

- [ ] **Step 4 : Écrire les fichiers de configuration réels**

`config/templates/classic.yaml` :

```yaml
# Style du prototype : Montserrat Black, mot prononcé en jaune, bandeau titre noir sur blanc
font: Montserrat Black
size: 80
color: "#FFFFFF"
highlight: "#FFD400"
outline: 7
shadow: 4
y: 1380
margin_x: 60
words_per_group: 3
max_chars: 18
uppercase: true
title_bar:
  enabled: true
  font: Montserrat ExtraBold
  size: 50
  margin_v: 70
```

`config/profiles/default.yaml` :

```yaml
template: classic
platforms: [tiktok, youtube, instagram]
rules:
  min_duration_s: 20
  max_duration_s: 90
  min_score: 7
  max_clips: 8
  excluded_flags: [sponsor, sensitive]
  required_hashtags: []
  required_mentions: []
  caption_suffix: ""
```

`config/framing.yaml` :

```yaml
# Surcharges des seuils de cadrage (voir FramingParams). Vide = valeurs validées sur le prototype.
{}
```

`config/platforms.yaml` : **vérifier chaque valeur sur la documentation officielle avant d'écrire le fichier**, et noter la source en commentaire :
- pour YouTube, les pages d'aide sur le titre et la description des vidéos, et celle sur les hashtags (au-delà d'un certain nombre, tous les hashtags sont ignorés) ;
- pour TikTok, la limite de caractères d'une légende ;
- pour Instagram, la limite de caractères d'une légende et le nombre maximum de hashtags.

Valeurs de départ, à corriger d'après ces sources :

```yaml
# Limites de métadonnées par plateforme — vérifiées le <date> sur :
#   youtube:   <URL de la page d'aide>
#   tiktok:    <URL>
#   instagram: <URL>
tiktok:
  has_title: false          # pas de titre séparé : tout est dans la légende
  max_title: null
  max_description: 4000
  max_hashtags: 5           # choix éditorial : peu de hashtags ciblés
  hashtags_in_description: true
youtube:
  has_title: true
  max_title: 100
  max_description: 5000
  max_hashtags: 3           # les 3 premiers s'affichent au-dessus du titre
  hashtags_in_description: true
instagram:
  has_title: false
  max_title: null
  max_description: 2200
  max_hashtags: 5
  hashtags_in_description: true
```

Remplacer `<date>` et les `<URL>` par la date et les pages réellement consultées. C'est une information, pas un paramètre : le fichier doit être complet avant le commit.

- [ ] **Step 5 : Vérifier que les tests passent et que la vraie config se charge**

Run : `docker compose run --rm test pytest tests/test_config.py -q && docker compose run --rm test python -c "from pathlib import Path; from clipfactory.config import *; t=load_templates(Path('config')); print(load_profiles(Path('config'), t), load_platforms(Path('config')))"`
Expected : 5 tests PASS, puis l'affichage du profil `default` et des 3 plateformes sans erreur.

- [ ] **Step 6 : Commit**

```bash
git add clipfactory/config.py config tests/test_config.py
git commit -m "feat(config): profils, modèles de style, limites des plateformes et seuils de cadrage"
```

---

### Task 4 : File d'attente PostgreSQL

**Files :**
- Create : `clipfactory/queue.py`, `tests/test_queue.py`

**Interfaces :**
- Consumes : `Task`, `TaskKind`, `TaskState` (tâche 2).
- Produces :
  - `utcnow() -> datetime` ;
  - `enqueue(s, kind, *, video_id=None, clip_id=None, payload=None, not_before=None) -> Task` (flush, **pas** de commit) ;
  - `claim(s, kinds, lease_s, now=None) -> Task | None` (**commit** lui-même) ;
  - `heartbeat(s, task_id, lease_s) -> None` (**commit** lui-même) ;
  - `complete(s, task, duration_ms) -> None`, `fail(s, task, error, *, permanent, now=None) -> bool` (renvoie `True` si l'échec est définitif), `wait_quota(s, task, until) -> None` (pas de commit) ;
  - les constantes `RETRY_DELAYS_S = (60, 300, 1500)` et `MAX_ATTEMPTS = 3`.

- [ ] **Step 1 : Écrire le test qui échoue**

`tests/test_queue.py` :

```python
import threading
from datetime import timedelta

from clipfactory.db.models import Task, TaskKind, TaskState
from clipfactory.queue import MAX_ATTEMPTS, claim, complete, enqueue, fail, heartbeat, utcnow, wait_quota


def test_claim_marks_running_and_leases(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id)
    session.commit()
    t = claim(session, {TaskKind.INGEST}, lease_s=600)
    assert t.state == TaskState.RUNNING and t.attempts == 1
    assert t.lease_until > utcnow() + timedelta(seconds=590)
    assert claim(session, {TaskKind.INGEST}, lease_s=600) is None


def test_claim_respects_kinds(session, video):
    enqueue(session, TaskKind.RENDER, video_id=video.id)
    session.commit()
    assert claim(session, {TaskKind.INGEST, TaskKind.SELECT}, 600) is None
    assert claim(session, {TaskKind.RENDER}, 600) is not None


def test_claim_skips_future_not_before(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id, not_before=utcnow() + timedelta(minutes=5))
    session.commit()
    assert claim(session, {TaskKind.INGEST}, 600) is None
    assert claim(session, {TaskKind.INGEST}, 600, now=utcnow() + timedelta(minutes=6)) is not None


def test_expired_lease_is_reclaimed(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id)
    session.commit()
    first = claim(session, {TaskKind.INGEST}, lease_s=1)
    again = claim(session, {TaskKind.INGEST}, 600, now=utcnow() + timedelta(seconds=5))
    assert again.id == first.id and again.attempts == 2


def test_heartbeat_extends_lease(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id)
    session.commit()
    t = claim(session, {TaskKind.INGEST}, lease_s=1)
    heartbeat(session, t.id, lease_s=600)
    assert claim(session, {TaskKind.INGEST}, 600, now=utcnow() + timedelta(seconds=5)) is None


def test_concurrent_claims_never_share_a_task(sf, video):
    with sf() as s:
        for _ in range(20):
            enqueue(s, TaskKind.INGEST, video_id=video.id)
        s.commit()
    got, lock = [], threading.Lock()

    def worker():
        with sf() as s:
            while (t := claim(s, {TaskKind.INGEST}, 600)) is not None:
                with lock:
                    got.append(t.id)

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert sorted(got) == list(range(1, 21))


def test_fail_retries_with_backoff_then_fails(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id)
    session.commit()
    now = utcnow()
    for attempt in range(1, MAX_ATTEMPTS + 1):
        t = claim(session, {TaskKind.INGEST}, 600, now=now)
        final = fail(session, t, "réseau", permanent=False, now=now)
        session.commit()
        assert final == (attempt == MAX_ATTEMPTS)
        now = now + timedelta(hours=1)
    assert t.state == TaskState.FAILED and t.error == "réseau"


def test_first_retry_waits_one_minute(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id)
    session.commit()
    now = utcnow()
    t = claim(session, {TaskKind.INGEST}, 600, now=now)
    fail(session, t, "x", permanent=False, now=now)
    session.commit()
    assert t.state == TaskState.PENDING and t.not_before == now + timedelta(seconds=60)


def test_permanent_fail(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id)
    session.commit()
    t = claim(session, {TaskKind.INGEST}, 600)
    assert fail(session, t, "vidéo privée", permanent=True) is True
    session.commit()
    assert t.state == TaskState.FAILED


def test_wait_quota_does_not_count_as_attempt(session, video):
    enqueue(session, TaskKind.SELECT, video_id=video.id)
    session.commit()
    t = claim(session, {TaskKind.SELECT}, 600)
    until = utcnow() + timedelta(hours=2)
    wait_quota(session, t, until)
    session.commit()
    assert t.state == TaskState.WAITING_QUOTA and t.attempts == 0
    assert claim(session, {TaskKind.SELECT}, 600) is None
    assert claim(session, {TaskKind.SELECT}, 600, now=until + timedelta(seconds=1)).id == t.id


def test_complete(session, video):
    enqueue(session, TaskKind.INGEST, video_id=video.id)
    session.commit()
    t = claim(session, {TaskKind.INGEST}, 600)
    complete(session, t, duration_ms=1234)
    session.commit()
    assert t.state == TaskState.DONE and t.duration_ms == 1234 and t.lease_until is None
    assert session.get(Task, t.id).finished_at is not None
```

- [ ] **Step 2 : Vérifier que le test échoue**

Run : `docker compose run --rm test pytest tests/test_queue.py -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.queue'`

- [ ] **Step 3 : Implémenter**

`clipfactory/queue.py` :

```python
"""File d'attente dans PostgreSQL : réservation par SELECT … FOR UPDATE SKIP LOCKED, avec bail renouvelable.

claim() et heartbeat() valident leur propre transaction ; les autres fonctions laissent l'appelant valider,
pour que terminer une tâche et créer les suivantes se fasse dans la même transaction.
"""
from collections.abc import Collection
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from clipfactory.db.models import Task, TaskKind, TaskState

RETRY_DELAYS_S = (60, 300, 1500)
MAX_ATTEMPTS = 3


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def enqueue(s: Session, kind: TaskKind, *, video_id: int | None = None, clip_id: int | None = None,
            payload: dict[str, Any] | None = None, not_before: datetime | None = None) -> Task:
    task = Task(kind=kind.value, video_id=video_id, clip_id=clip_id, payload=payload or {},
                state=TaskState.PENDING.value, not_before=not_before)
    s.add(task)
    s.flush()
    return task


def claim(s: Session, kinds: Collection[TaskKind], lease_s: int, now: datetime | None = None) -> Task | None:
    now = now or utcnow()
    ready = and_(Task.state.in_([TaskState.PENDING, TaskState.WAITING_QUOTA]),
                 or_(Task.not_before.is_(None), Task.not_before <= now))
    abandoned = and_(Task.state == TaskState.RUNNING, Task.lease_until < now)  # worker mort : bail expiré
    stmt = (select(Task).where(Task.kind.in_([k.value for k in kinds]), or_(ready, abandoned))
            .order_by(Task.id).limit(1).with_for_update(skip_locked=True))
    task = s.execute(stmt).scalar_one_or_none()
    if task is None:
        s.rollback()
        return None
    task.state = TaskState.RUNNING.value
    task.attempts += 1
    task.lease_until = now + timedelta(seconds=lease_s)
    task.started_at = now
    s.commit()
    return task


def heartbeat(s: Session, task_id: int, lease_s: int) -> None:
    s.execute(update(Task).where(Task.id == task_id, Task.state == TaskState.RUNNING)
              .values(lease_until=utcnow() + timedelta(seconds=lease_s)))
    s.commit()


def complete(s: Session, task: Task, duration_ms: int) -> None:
    task.state = TaskState.DONE.value
    task.finished_at = utcnow()
    task.duration_ms = duration_ms
    task.lease_until = None
    task.error = None


def fail(s: Session, task: Task, error: str, *, permanent: bool, now: datetime | None = None) -> bool:
    """Réessaie après 1, 5 puis 25 min ; échec définitif si `permanent` ou après MAX_ATTEMPTS."""
    now = now or utcnow()
    task.error = error[:4000]
    task.lease_until = None
    if permanent or task.attempts >= MAX_ATTEMPTS:
        task.state = TaskState.FAILED.value
        task.finished_at = now
        return True
    task.state = TaskState.PENDING.value
    task.not_before = now + timedelta(seconds=RETRY_DELAYS_S[task.attempts - 1])
    return False


def wait_quota(s: Session, task: Task, until: datetime) -> None:
    """Met la tâche en attente du quota ; ce passage ne compte pas comme une tentative."""
    task.state = TaskState.WAITING_QUOTA.value
    task.not_before = until
    task.lease_until = None
    task.attempts = max(0, task.attempts - 1)
```

- [ ] **Step 4 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/test_queue.py -q`
Expected : PASS (11 tests)

- [ ] **Step 5 : Commit**

```bash
git add clipfactory/queue.py tests/test_queue.py
git commit -m "feat(queue): file d'attente PostgreSQL avec bail, reprises et attente de quota"
```

---

### Task 5 : Enchaînement des étapes et boucle des workers

**Files :**
- Create : `clipfactory/pipeline/__init__.py` (vide), `clipfactory/pipeline/graph.py`, `clipfactory/pipeline/registry.py`, `clipfactory/workers/__init__.py` (vide), `clipfactory/workers/run.py`, `tests/pipeline/__init__.py` (vide), `tests/pipeline/test_graph.py`, `tests/test_worker.py`

**Interfaces :**
- Consumes : la file (tâche 4), les modèles (tâche 2), les erreurs (tâche 1).
- Produces :
  - `Handler = Callable[[Session, Task], None]` ;
  - `next_tasks(s, task) -> None` ;
  - `update_video_state(s, video_id) -> None` ;
  - `video_id_of(s, task) -> int | None` ;
  - `on_final_failure(s, task) -> None` ;
  - `handlers_for(role: Literal["gpu", "io"]) -> dict[TaskKind, Handler]`, avec des imports paresseux vers les chemins de `HANDLER_PATHS`, qui fixe **le nom de chaque handler** des tâches 6 à 19 ;
  - `process_one(sf, kinds, handlers, lease_s) -> bool` ;
  - `main(role) -> None`, lancé par `python -m clipfactory.workers.run gpu|io`.

Règles d'enchaînement (spec §5) :

| Après | On enchaîne |
|---|---|
| `ingest` | `transcribe`, sauf si la vidéo est un doublon |
| `transcribe` | `select` |
| `select` | `metadata` (vidéo) et `refine` pour chaque clip en `analyzing` |
| `refine` | `analyze` |
| `analyze` | `render` |
| `render` | `qa`, sauf si `payload["chain"]` est `False` |

- [ ] **Step 1 : Écrire les tests qui échouent**

`tests/pipeline/test_graph.py` :

```python
from clipfactory.db.models import Clip, ClipState, Moment, Task, TaskKind, TaskState, VideoState
from clipfactory.pipeline.graph import next_tasks, on_final_failure, update_video_state
from clipfactory.queue import complete, enqueue


def kinds(session):
    return sorted((t.kind, t.video_id, t.clip_id) for t in session.query(Task).filter(Task.state == "pending"))


def add_clip(session, video, state=ClipState.ANALYZING):
    m = Moment(video_id=video.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="",
               flags=[], selected=True, prompt_version="select/v1")
    c = Clip(video_id=video.id, moment=m, start_s=0, end_s=30, state=state)
    session.add(c)
    session.flush()
    return c


def finish(session, kind, **ids):
    t = enqueue(session, kind, **ids)
    t.state = TaskState.RUNNING
    complete(session, t, 10)
    next_tasks(session, t)
    session.flush()
    return t


def test_ingest_then_transcribe(session, video):
    finish(session, TaskKind.INGEST, video_id=video.id)
    assert kinds(session) == [("transcribe", video.id, None)]


def test_duplicate_stops_the_chain(session, video):
    video.state = VideoState.DUPLICATE
    finish(session, TaskKind.INGEST, video_id=video.id)
    assert kinds(session) == []


def test_select_fans_out_to_metadata_and_clips(session, video):
    c1, c2 = add_clip(session, video), add_clip(session, video)
    finish(session, TaskKind.SELECT, video_id=video.id)
    assert kinds(session) == sorted([("metadata", video.id, None), ("refine", None, c1.id), ("refine", None, c2.id)])


def test_clip_chain_and_rerender_without_qa(session, video):
    c = add_clip(session, video)
    for done, nxt in [(TaskKind.REFINE, "analyze"), (TaskKind.ANALYZE, "render"), (TaskKind.RENDER, "qa")]:
        finish(session, done, clip_id=c.id)
        assert kinds(session)[-1][0] == nxt
        session.query(Task).filter(Task.state == "pending").delete()
    t = enqueue(session, TaskKind.RENDER, clip_id=c.id, payload={"chain": False})
    complete(session, t, 1)
    next_tasks(session, t)
    assert kinds(session) == []


def test_video_done_when_no_open_task(session, video):
    c = add_clip(session, video)
    finish(session, TaskKind.QA, clip_id=c.id)
    assert video.state == VideoState.DONE
    enqueue(session, TaskKind.RENDER, clip_id=c.id)
    update_video_state(session, video.id)
    assert video.state == VideoState.PROCESSING


def test_final_failure_marks_video_or_clip(session, video):
    c = add_clip(session, video)
    t = enqueue(session, TaskKind.ANALYZE, clip_id=c.id)
    t.error = "boom"
    on_final_failure(session, t)
    assert c.state == ClipState.AUTO_REJECTED and c.qa_report == {"error": "boom"}
    t2 = enqueue(session, TaskKind.TRANSCRIBE, video_id=video.id)
    t2.error = "illisible"
    on_final_failure(session, t2)
    assert video.state == VideoState.FAILED and video.error == "illisible"
```

`tests/test_worker.py` :

```python
from datetime import timedelta

from clipfactory.db.models import Task, TaskKind, TaskState, Video, VideoState
from clipfactory.errors import PermanentError, QuotaExceeded
from clipfactory.queue import enqueue, utcnow
from clipfactory.workers.run import process_one


def setup_task(sf, video, kind=TaskKind.INGEST):
    with sf() as s:
        t = enqueue(s, kind, video_id=video.id)
        s.commit()
        return t.id


def state(sf, task_id):
    with sf() as s:
        return s.get(Task, task_id)


def test_success_chains_next_task(sf, video):
    tid = setup_task(sf, video)
    assert process_one(sf, {TaskKind.INGEST}, {TaskKind.INGEST: lambda s, t: None}, lease_s=60)
    assert state(sf, tid).state == TaskState.DONE
    with sf() as s:
        assert [t.kind for t in s.query(Task).filter(Task.state == "pending")] == ["transcribe"]


def test_nothing_to_do(sf, video):
    assert process_one(sf, {TaskKind.INGEST}, {}, lease_s=60) is False


def test_transient_error_is_retried(sf, video):
    tid = setup_task(sf, video)

    def boom(s, t):
        raise RuntimeError("réseau coupé")

    process_one(sf, {TaskKind.INGEST}, {TaskKind.INGEST: boom}, lease_s=60)
    t = state(sf, tid)
    assert t.state == TaskState.PENDING and "réseau coupé" in t.error and t.not_before > utcnow()


def test_changes_are_rolled_back_on_error(sf, video):
    setup_task(sf, video)

    def half(s, t):
        s.get(Video, t.video_id).title = "ne doit pas rester"
        raise RuntimeError("x")

    process_one(sf, {TaskKind.INGEST}, {TaskKind.INGEST: half}, lease_s=60)
    with sf() as s:
        assert s.get(Video, video.id).title is None


def test_permanent_error_fails_video(sf, video):
    tid = setup_task(sf, video)

    def private(s, t):
        raise PermanentError("vidéo privée")

    process_one(sf, {TaskKind.INGEST}, {TaskKind.INGEST: private}, lease_s=60)
    assert state(sf, tid).state == TaskState.FAILED
    with sf() as s:
        assert s.get(Video, video.id).state == VideoState.FAILED


def test_quota_puts_task_on_hold(sf, video):
    tid = setup_task(sf, video, TaskKind.SELECT)
    until = utcnow() + timedelta(hours=3)

    def quota(s, t):
        raise QuotaExceeded(until)

    process_one(sf, {TaskKind.SELECT}, {TaskKind.SELECT: quota}, lease_s=60)
    t = state(sf, tid)
    assert t.state == TaskState.WAITING_QUOTA and abs((t.not_before - until).total_seconds()) < 1


def test_registry_covers_each_role():
    from clipfactory.db.models import GPU_KINDS, IO_KINDS
    from clipfactory.pipeline.registry import handlers_for

    assert set(handlers_for("gpu")) == GPU_KINDS
    assert set(handlers_for("io")) == IO_KINDS
```

- [ ] **Step 2 : Vérifier que les tests échouent**

Run : `docker compose run --rm test pytest tests/pipeline/test_graph.py tests/test_worker.py -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.pipeline.graph'`

- [ ] **Step 3 : Implémenter**

`clipfactory/pipeline/graph.py` :

```python
"""Enchaînement des étapes (spec §5) et état des vidéos."""
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from clipfactory.db.models import OPEN_TASK_STATES, Clip, ClipState, Task, TaskKind, Video, VideoState
from clipfactory.queue import enqueue

_FINAL_VIDEO_STATES = (VideoState.NO_CLIPS, VideoState.FAILED, VideoState.DUPLICATE)


def video_id_of(s: Session, task: Task) -> int | None:
    if task.video_id is not None:
        return task.video_id
    if task.clip_id is not None:
        return s.get(Clip, task.clip_id).video_id
    return None


def next_tasks(s: Session, task: Task) -> None:
    kind = TaskKind(task.kind)
    if kind is TaskKind.INGEST:
        if s.get(Video, task.video_id).state != VideoState.DUPLICATE:
            enqueue(s, TaskKind.TRANSCRIBE, video_id=task.video_id)
    elif kind is TaskKind.TRANSCRIBE:
        enqueue(s, TaskKind.SELECT, video_id=task.video_id)
    elif kind is TaskKind.SELECT:
        clips = s.scalars(select(Clip).where(Clip.video_id == task.video_id,
                                             Clip.state == ClipState.ANALYZING).order_by(Clip.id)).all()
        if clips:
            enqueue(s, TaskKind.METADATA, video_id=task.video_id)
        for clip in clips:
            enqueue(s, TaskKind.REFINE, clip_id=clip.id)
    elif kind is TaskKind.REFINE:
        enqueue(s, TaskKind.ANALYZE, clip_id=task.clip_id)
    elif kind is TaskKind.ANALYZE:
        enqueue(s, TaskKind.RENDER, clip_id=task.clip_id)
    elif kind is TaskKind.RENDER and task.payload.get("chain", True):
        enqueue(s, TaskKind.QA, clip_id=task.clip_id)
    update_video_state(s, video_id_of(s, task))


def update_video_state(s: Session, video_id: int | None) -> None:
    if video_id is None:
        return
    video = s.get(Video, video_id)
    if video.state in _FINAL_VIDEO_STATES:
        return
    s.flush()
    clip_ids = select(Clip.id).where(Clip.video_id == video_id)
    n_open = s.scalar(select(func.count()).select_from(Task).where(
        Task.state.in_(OPEN_TASK_STATES), or_(Task.video_id == video_id, Task.clip_id.in_(clip_ids))))
    video.state = VideoState.DONE if n_open == 0 else VideoState.PROCESSING


def on_final_failure(s: Session, task: Task) -> None:
    """Échec définitif : un clip passe en auto_rejected, une étape de vidéo fait échouer la vidéo."""
    if task.clip_id is not None:
        clip = s.get(Clip, task.clip_id)
        clip.state = ClipState.AUTO_REJECTED
        clip.qa_report = {"error": task.error}
        update_video_state(s, clip.video_id)
    elif task.video_id is not None:
        video = s.get(Video, task.video_id)
        video.state = VideoState.FAILED
        video.error = task.error
```

`clipfactory/pipeline/registry.py` :

```python
"""Associe chaque type de tâche à son handler.

Imports paresseux : l'image légère n'a pas torch, et un module n'est chargé qu'à la première tâche de son type.
Les modules sont créés par les tâches 6 à 19 du plan.
"""
import importlib
from collections.abc import Callable
from functools import cache
from typing import Literal

from sqlalchemy.orm import Session

from clipfactory.db.models import GPU_KINDS, IO_KINDS, Task, TaskKind

Handler = Callable[[Session, Task], None]

HANDLER_PATHS: dict[TaskKind, str] = {
    TaskKind.INGEST: "clipfactory.pipeline.ingest:ingest",
    TaskKind.TRANSCRIBE: "clipfactory.pipeline.transcribe:transcribe",
    TaskKind.SELECT: "clipfactory.pipeline.select:select_moments",
    TaskKind.METADATA: "clipfactory.pipeline.metadata:write_metadata",
    TaskKind.REFINE: "clipfactory.pipeline.refine:refine",
    TaskKind.ANALYZE: "clipfactory.pipeline.analyze.handler:analyze",
    TaskKind.RENDER: "clipfactory.pipeline.render.handler:render",
    TaskKind.QA: "clipfactory.pipeline.qa:qa",
    TaskKind.CLEANUP: "clipfactory.pipeline.cleanup:cleanup",
}


@cache
def resolve(path: str) -> Handler:
    module, name = path.split(":")
    return getattr(importlib.import_module(module), name)


def _lazy(path: str) -> Handler:
    def handler(s: Session, task: Task) -> None:
        resolve(path)(s, task)
    return handler


def handlers_for(role: Literal["gpu", "io"]) -> dict[TaskKind, Handler]:
    kinds = GPU_KINDS if role == "gpu" else IO_KINDS
    return {k: _lazy(HANDLER_PATHS[k]) for k in kinds}
```

`clipfactory/workers/run.py` :

```python
"""Boucle des workers : réserve une tâche, exécute son handler, enchaîne les suivantes.

Rôle "gpu" : une tâche à la fois. Rôle "io" : plusieurs boucles en parallèle (téléchargements, cerveau).
"""
import logging
import sys
import threading
import time
import traceback
from collections.abc import Collection
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy.orm import Session, sessionmaker

from clipfactory.db.models import GPU_KINDS, IO_KINDS, Task, TaskKind
from clipfactory.errors import PermanentError, QuotaExceeded
from clipfactory.pipeline.graph import next_tasks, on_final_failure
from clipfactory.pipeline.registry import Handler, handlers_for
from clipfactory.queue import claim, complete, fail, heartbeat, wait_quota

log = logging.getLogger("clipfactory.worker")


class Heartbeat:
    """Renouvelle le bail de la tâche tant qu'elle tourne (tous les tiers de bail)."""

    def __init__(self, sf: sessionmaker[Session], task_id: int, lease_s: int):
        self.sf, self.task_id, self.lease_s = sf, task_id, lease_s
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self._stop.wait(self.lease_s / 3):
            try:
                with self.sf() as s:
                    heartbeat(s, self.task_id, self.lease_s)
            except Exception:  # un raté de bail ne doit pas tuer la tâche
                log.exception("heartbeat")

    def __enter__(self) -> "Heartbeat":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        self._thread.join(timeout=5)


def process_one(sf: sessionmaker[Session], kinds: Collection[TaskKind], handlers: dict[TaskKind, Handler],
                lease_s: int) -> bool:
    with sf() as s:
        claimed = claim(s, kinds, lease_s)
    if claimed is None:
        return False
    task_id = claimed.id
    t0 = time.monotonic()
    with Heartbeat(sf, task_id, lease_s):
        try:
            with sf() as s:
                task = s.get(Task, task_id)
                handlers[TaskKind(task.kind)](s, task)
                complete(s, task, int((time.monotonic() - t0) * 1000))
                next_tasks(s, task)
                s.commit()
            return True
        except QuotaExceeded as e:
            with sf() as s:
                wait_quota(s, s.get(Task, task_id), e.until)
                s.commit()
        except PermanentError as e:
            _record_failure(sf, task_id, str(e), permanent=True)
        except Exception:
            _record_failure(sf, task_id, traceback.format_exc(limit=8), permanent=False)
    return True


def _record_failure(sf: sessionmaker[Session], task_id: int, error: str, *, permanent: bool) -> None:
    with sf() as s:
        task = s.get(Task, task_id)
        if fail(s, task, error, permanent=permanent):
            on_final_failure(s, task)
        s.commit()


def _loop(sf: sessionmaker[Session], kinds: Collection[TaskKind], handlers: dict[TaskKind, Handler],
          lease_s: int, poll_s: float) -> None:
    while True:
        try:
            worked = process_one(sf, kinds, handlers, lease_s)
        except Exception:  # base pas encore migrée, connexion perdue… : on retente plus tard
            log.exception("boucle du worker")
            worked = False
        if not worked:
            time.sleep(poll_s)


def main(role: str) -> None:
    from clipfactory.db.session import session_factory
    from clipfactory.settings import get_settings

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = get_settings()
    sf = session_factory()
    handlers = handlers_for(role)
    kinds = GPU_KINDS if role == "gpu" else IO_KINDS
    log.info("worker %s prêt pour %s", role, sorted(k.value for k in handlers))
    if role == "gpu":
        _loop(sf, kinds, handlers, settings.lease_seconds, settings.poll_interval_s)
        return
    with ThreadPoolExecutor(settings.io_concurrency) as pool:
        for _ in range(settings.io_concurrency):
            pool.submit(_loop, sf, kinds, handlers, settings.lease_seconds, settings.poll_interval_s)


if __name__ == "__main__":
    main(sys.argv[1])
```

(La tâche 19 ajoute au rôle `io` un fil qui planifie le nettoyage quotidien.)

- [ ] **Step 4 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/pipeline/test_graph.py tests/test_worker.py -q`
Expected : PASS (13 tests)

- [ ] **Step 5 : Commit**

```bash
git add clipfactory/pipeline clipfactory/workers tests/pipeline tests/test_worker.py
git commit -m "feat(worker): enchaînement des étapes et boucle des workers"
```

---

### Task 6 : Médias, mots et transcription

**Files :**
- Create : `clipfactory/media.py`, `clipfactory/pipeline/words.py`, `clipfactory/pipeline/transcribe.py`, `tests/helpers.py`, `tests/test_media.py`, `tests/pipeline/test_words.py`, `tests/pipeline/test_transcribe_gpu.py`

**Interfaces :**
- Consumes : `video_dir`, `atomic_write_text` (tâche 1) ; `Video`, `Task` (tâche 2) ; `get_settings()`.
- Produces :
  - `VideoInfo(width: int, height: int, fps: float, fps_str: str, duration: float)`, `probe(path) -> VideoInfo` ;
  - `read_audio(path, start=None, end=None, sr=16000) -> np.ndarray` (float32 mono) ;
  - `iter_frames(path, start, end, width, height) -> Iterator[np.ndarray]` (BGR uint8), `read_frames(...) -> np.ndarray` de forme `[N, H, W, 3]` ;
  - `Word` (TypedDict `w`, `s`, `e`, `p`), `merge_fragments(words, max_gap=0.3) -> list[Word]`, `words_between(words, start, end) -> list[Word]`, `load_transcript(path) -> dict` ;
  - le handler `transcribe(s, task)` et `whisper_model(name)` (mis en cache, réutilisé par la tâche 18) ;
  - le helper de test `make_test_video(path, seconds=2.0, size="320x240", fps=25, audio_filter=None) -> Path`.
- Format de `transcript.json` : `{"language": str, "duration": float, "segments": [{"start", "end", "text"}], "words": [Word]}`.

- [ ] **Step 1 : Écrire le helper de test et les tests qui échouent**

`tests/helpers.py` :

```python
import subprocess
from pathlib import Path


def make_test_video(path: Path, seconds: float = 2.0, size: str = "320x240", fps: int = 25,
                    audio_filter: str | None = None) -> Path:
    """Vidéo de test (mire + son sinusoïdal). `audio_filter` permet par exemple de créer un silence."""
    path.parent.mkdir(parents=True, exist_ok=True)
    audio = f"sine=frequency=440:duration={seconds}" + (f",{audio_filter}" if audio_filter else "")
    subprocess.run(["ffmpeg", "-v", "error", "-y",
                    "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={fps}:duration={seconds}",
                    "-f", "lavfi", "-i", audio,
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)], check=True)
    return path
```

`tests/test_media.py` :

```python
import subprocess

import numpy as np
import pytest

from clipfactory.media import probe, read_audio, read_frames
from tests.helpers import make_test_video


@pytest.fixture
def clip(tmp_path):
    return make_test_video(tmp_path / "v.mp4", seconds=2, size="320x240", fps=25)


def test_probe(clip):
    info = probe(clip)
    assert (info.width, info.height, info.fps_str) == (320, 240, "25/1")
    assert info.fps == 25 and abs(info.duration - 2) < 0.1


def test_read_audio_full(clip):
    a = read_audio(clip)
    assert a.dtype == np.float32 and abs(len(a) - 32000) < 1600 and np.abs(a).max() > 0.1


def test_read_audio_window(clip):
    assert abs(len(read_audio(clip, 0.5, 1.5)) - 16000) < 800


def test_read_frames(clip):
    f = read_frames(clip, 0.0, 1.0, 64, 36)
    assert f.shape[1:] == (36, 64, 3) and 24 <= f.shape[0] <= 26 and f.dtype == np.uint8


def test_probe_unreadable(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    with pytest.raises(subprocess.CalledProcessError):
        probe(bad)
```

`tests/pipeline/test_words.py` :

```python
from clipfactory.pipeline.words import merge_fragments, words_between


def w(text, s, e):
    return {"w": text, "s": s, "e": e, "p": 0.9}


def test_merge_fragments_glues_pieces_without_leading_space():
    raw = [w(" Et", 0, 0.2), w(" l", 0.2, 0.3), w("'IA", 0.3, 0.6), w(" pose", 1.0, 1.2), w("-moi", 1.2, 1.4),
           w(" loin", 3.0, 3.2), w("tain", 3.6, 3.8)]
    merged = merge_fragments(raw)
    assert [x["w"] for x in merged] == [" Et", " l'IA", " pose-moi", " loin", "tain"]
    assert merged[1]["s"] == 0.2 and merged[1]["e"] == 0.6


def test_words_between():
    words = [w(" a", 0, 1), w(" b", 1, 2), w(" c", 2, 3)]
    assert [x["w"] for x in words_between(words, 1.0, 3.0)] == [" b", " c"]
```

`tests/pipeline/test_transcribe_gpu.py` :

```python
import json
import shutil
from pathlib import Path

import pytest

from clipfactory.db.models import TaskKind
from clipfactory.pipeline.transcribe import transcribe
from clipfactory.queue import enqueue
from clipfactory.storage import video_dir

FIXTURE = Path("/app/data/fixtures/fr_short.mp4")
pytestmark = pytest.mark.gpu


@pytest.mark.skipif(not FIXTURE.exists(), reason="fixture locale absente (voir tâche 6, étape 5)")
def test_transcribe_french_fixture(session, video, data_dir):
    dest = video_dir(video.id) / "source.mp4"
    dest.parent.mkdir(parents=True)
    shutil.copy(FIXTURE, dest)
    transcribe(session, enqueue(session, TaskKind.TRANSCRIBE, video_id=video.id))
    data = json.loads((video_dir(video.id) / "transcript.json").read_text())
    assert data["language"] == "fr" and video.language == "fr"
    assert len(data["words"]) > 50 and data["segments"]
    assert all(" '" not in x["w"] for x in data["words"])  # fragments recollés
```

- [ ] **Step 2 : Vérifier que les tests échouent**

Run : `docker compose run --rm test pytest tests/test_media.py tests/pipeline/test_words.py -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.media'`

- [ ] **Step 3 : Implémenter les médias et les mots**

`clipfactory/media.py` :

```python
"""Accès aux médias via ffmpeg/ffprobe : informations, audio mono, images brutes."""
import json
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class VideoInfo:
    width: int
    height: int
    fps: float
    fps_str: str
    duration: float


def probe(path: Path) -> VideoInfo:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,r_frame_rate:format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True).stdout
    data = json.loads(out)
    if not data.get("streams"):
        raise subprocess.CalledProcessError(1, "ffprobe", output="aucun flux vidéo")
    stream = data["streams"][0]
    num, den = map(int, stream["r_frame_rate"].split("/"))
    return VideoInfo(int(stream["width"]), int(stream["height"]), num / den, stream["r_frame_rate"],
                     float(data["format"]["duration"]))


def _seek(start: float | None, end: float | None) -> list[str]:
    args = []
    if start is not None:
        args += ["-ss", f"{max(start, 0):.3f}"]
    if end is not None:
        args += ["-to", f"{end:.3f}"]
    return args


def read_audio(path: Path, start: float | None = None, end: float | None = None, sr: int = 16000) -> np.ndarray:
    cmd = ["ffmpeg", "-v", "error", *_seek(start, end), "-i", str(path), "-ac", "1", "-ar", str(sr),
           "-f", "s16le", "-"]
    pcm = subprocess.run(cmd, capture_output=True, check=True).stdout
    return np.frombuffer(pcm, np.int16).astype(np.float32) / 32768


def iter_frames(path: Path, start: float | None, end: float | None, width: int, height: int) -> Iterator[np.ndarray]:
    cmd = ["ffmpeg", "-v", "error", *_seek(start, end), "-i", str(path), "-vf", f"scale={width}:{height}",
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    size = width * height * 3
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        while len(buf := proc.stdout.read(size)) == size:
            yield np.frombuffer(buf, np.uint8).reshape(height, width, 3)
    if proc.returncode not in (0, None, -13):  # -13 : on a fermé le tube avant la fin
        raise subprocess.CalledProcessError(proc.returncode, cmd)


def read_frames(path: Path, start: float | None, end: float | None, width: int, height: int) -> np.ndarray:
    frames = list(iter_frames(path, start, end, width, height))
    return np.stack(frames) if frames else np.zeros((0, height, width, 3), np.uint8)
```

`clipfactory/pipeline/words.py` :

```python
"""Mots horodatés de la transcription."""
import json
from pathlib import Path
from typing import TypedDict


class Word(TypedDict):
    w: str   # texte tel que produit par Whisper (espace initial = nouveau mot)
    s: float
    e: float
    p: float


def merge_fragments(words: list[Word], max_gap: float = 0.3) -> list[Word]:
    """Recolle les morceaux sans espace initial (« l » + « 'IA », « pose » + « -moi »)."""
    out: list[Word] = []
    for w in words:
        if out and not w["w"].startswith(" ") and w["s"] - out[-1]["e"] < max_gap:
            out[-1] = Word(w=out[-1]["w"] + w["w"], s=out[-1]["s"], e=w["e"], p=min(out[-1]["p"], w["p"]))
        else:
            out.append(Word(**w))
    return out


def words_between(words: list[Word], start: float, end: float) -> list[Word]:
    return [w for w in words if w["s"] >= start - 1e-6 and w["e"] <= end + 1e-6]


def load_transcript(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))
```

- [ ] **Step 4 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/test_media.py tests/pipeline/test_words.py -q`
Expected : PASS (7 tests)

- [ ] **Step 5 : Créer la fixture locale et implémenter la transcription**

La fixture reste hors de git. C'est un extrait de 35 s de la vidéo française du prototype :

```bash
mkdir -p data/fixtures
docker compose run --rm test ffmpeg -v error -y -ss 88 -t 35 -i runs/kYNwdRnb4ks/source.mp4 -c copy data/fixtures/fr_short.mp4
```

`clipfactory/pipeline/transcribe.py` :

```python
"""Étape transcribe : Whisper sur GPU, langue détectée, horodatage par mot."""
import json
from functools import lru_cache

from sqlalchemy.orm import Session

from clipfactory.db.models import Task, Video
from clipfactory.media import read_audio
from clipfactory.pipeline.words import merge_fragments
from clipfactory.settings import get_settings
from clipfactory.storage import atomic_write_text, video_dir


@lru_cache(maxsize=1)
def whisper_model(name: str):
    from faster_whisper import WhisperModel
    return WhisperModel(name, device="cuda", compute_type="float16")


def transcribe(s: Session, task: Task) -> None:
    video = s.get(Video, task.video_id)
    # l'audio est décodé par ffmpeg : l'API fichier de faster-whisper casse avec la version de PyAV installée
    audio = read_audio(video_dir(video.id) / "source.mp4")
    segments, info = whisper_model(get_settings().whisper_model).transcribe(
        audio, language=None, word_timestamps=True, beam_size=5,
        vad_filter=True, vad_parameters={"min_silence_duration_ms": 300})
    segs, raw = [], []
    for seg in segments:
        segs.append({"start": seg.start, "end": seg.end, "text": seg.text.strip()})
        raw += [{"w": w.word, "s": w.start, "e": w.end, "p": round(w.probability, 3)} for w in seg.words or []]
    data = {"language": info.language, "duration": info.duration, "segments": segs, "words": merge_fragments(raw)}
    atomic_write_text(video_dir(video.id) / "transcript.json", json.dumps(data, ensure_ascii=False))
    video.language = info.language
```

- [ ] **Step 6 : Vérifier la transcription sur GPU**

Run : `docker compose build test-gpu && docker compose run --rm test-gpu pytest -m gpu tests/pipeline/test_transcribe_gpu.py -q`
Expected : PASS (1 test). Le premier lancement télécharge le modèle, soit environ 3 Go dans le volume `model-cache`.

- [ ] **Step 7 : Commit**

```bash
git add clipfactory/media.py clipfactory/pipeline/words.py clipfactory/pipeline/transcribe.py tests/helpers.py tests/test_media.py tests/pipeline/test_words.py tests/pipeline/test_transcribe_gpu.py
git commit -m "feat(transcribe): accès médias, mots horodatés et transcription Whisper"
```

---

### Task 7 : Ingestion (URL ou fichier local)

**Files :**
- Create : `clipfactory/pipeline/ingest.py`, `tests/pipeline/test_ingest.py`

**Interfaces :**
- Consumes : `probe` (tâche 6), `video_dir`, `atomic_path`, `PermanentError` (tâche 1), `Video`, `VideoState` (tâche 2), `get_settings()`.
- Produces :
  - `is_permanent_download_error(message: str) -> bool` ;
  - `sha256_file(path) -> str` ;
  - `download(url, dest_dir) -> tuple[Path, dict]` ;
  - le handler `ingest(s, task)`, qui écrit `data/videos/<id>/source.mp4` et remplit `sha256`, `width`, `height`, `fps`, `fps_str`, `duration_s`, `title` et `channel`, ou passe la vidéo en `duplicate` avec `duplicate_of`.

- [ ] **Step 1 : Écrire les tests qui échouent**

`tests/pipeline/test_ingest.py` :

```python
import shutil

import pytest

from clipfactory.db.models import TaskKind, Video, VideoState
from clipfactory.errors import PermanentError
from clipfactory.pipeline import ingest as ingest_mod
from clipfactory.pipeline.ingest import ingest, is_permanent_download_error
from clipfactory.queue import enqueue
from clipfactory.storage import video_dir
from tests.helpers import make_test_video


def run(session, video):
    ingest(session, enqueue(session, TaskKind.INGEST, video_id=video.id))


def local_video(session, profile, path):
    v = Video(source_path=str(path), profile_id=profile.id)
    session.add(v)
    session.commit()
    return v


def test_local_file_ingest(session, profile, data_dir):
    v = local_video(session, profile, make_test_video(data_dir / "inbox" / "talk.mp4"))
    run(session, v)
    assert (video_dir(v.id) / "source.mp4").exists()
    assert len(v.sha256) == 64 and (v.width, v.height, v.fps_str) == (320, 240, "25/1")
    assert v.title == "talk" and v.state == VideoState.PROCESSING and abs(v.duration_s - 2) < 0.1


def test_file_outside_inbox_is_refused(session, profile, data_dir):
    v = local_video(session, profile, make_test_video(data_dir / "elsewhere" / "x.mp4"))
    with pytest.raises(PermanentError, match="inbox"):
        run(session, v)


def test_unreadable_file_is_permanent(session, profile, data_dir):
    bad = data_dir / "inbox" / "bad.mp4"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"nope")
    with pytest.raises(PermanentError, match="illisible"):
        run(session, local_video(session, profile, bad))


def test_duplicate_file_is_marked(session, profile, data_dir):
    src = make_test_video(data_dir / "inbox" / "a.mp4")
    shutil.copy(src, data_dir / "inbox" / "b.mp4")
    first = local_video(session, profile, src)
    run(session, first)
    second = local_video(session, profile, data_dir / "inbox" / "b.mp4")
    run(session, second)
    assert second.state == VideoState.DUPLICATE and second.duplicate_of == first.id and second.sha256 is None
    assert not (video_dir(second.id) / "source.mp4").exists()


def test_url_download(monkeypatch, session, video, data_dir):
    def fake_download(url, dest_dir):
        return make_test_video(dest_dir / "dl.mp4"), {"title": "Vegas", "channel": "Sara"}

    monkeypatch.setattr(ingest_mod, "download", fake_download)
    run(session, video)
    assert (video.title, video.channel) == ("Vegas", "Sara")
    assert [p.name for p in video_dir(video.id).iterdir()] == ["source.mp4"]  # dossier temporaire nettoyé


@pytest.mark.parametrize("msg,permanent", [
    ("ERROR: [youtube] abc: Private video. Sign in if you've been granted access", True),
    ("ERROR: [youtube] abc: Video unavailable. This video has been removed by the uploader", True),
    ("ERROR: Unsupported URL: https://example.com", True),
    ("ERROR: unable to download video data: HTTP Error 503: Service Unavailable", False),
    ("ERROR: [youtube] abc: Sign in to confirm you're not a bot", False),
])
def test_download_error_classification(msg, permanent):
    assert is_permanent_download_error(msg) is permanent
```

- [ ] **Step 2 : Vérifier que les tests échouent**

Run : `docker compose run --rm test pytest tests/pipeline/test_ingest.py -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.pipeline.ingest'`

- [ ] **Step 3 : Implémenter**

`clipfactory/pipeline/ingest.py` :

```python
"""Étape ingest : récupère la vidéo (URL via yt-dlp, ou fichier de data/inbox), la décrit, détecte les doublons."""
import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import yt_dlp
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.db.models import Task, Video, VideoState
from clipfactory.errors import PermanentError
from clipfactory.media import probe
from clipfactory.settings import get_settings
from clipfactory.storage import atomic_path, video_dir

_PERMANENT = ("private video", "video unavailable", "has been removed", "unsupported url",
              "account associated with this video has been terminated", "not available in your country",
              "members-only", "this live event will begin")


def is_permanent_download_error(message: str) -> bool:
    m = message.lower()
    return any(p in m for p in _PERMANENT)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def download(url: str, dest_dir: Path) -> tuple[Path, dict]:
    opts = {"format": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080]/b",
            "merge_output_format": "mp4", "outtmpl": str(dest_dir / "dl.%(ext)s"),
            "quiet": True, "noprogress": True}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    return dest_dir / "dl.mp4", info


def ingest(s: Session, task: Task) -> None:
    video = s.get(Video, task.video_id)
    video.state = VideoState.PROCESSING
    vdir = video_dir(video.id)
    vdir.mkdir(parents=True, exist_ok=True)
    dest = vdir / "source.mp4"
    if video.url:
        tmp = Path(tempfile.mkdtemp(dir=vdir))
        try:
            try:
                path, info = download(video.url, tmp)
            except yt_dlp.utils.DownloadError as e:
                if is_permanent_download_error(str(e)):
                    raise PermanentError(str(e)) from e
                raise
            os.replace(path, dest)
            video.title = info.get("title")
            video.channel = info.get("channel") or info.get("uploader")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    else:
        src = Path(video.source_path)
        inbox = (get_settings().data_dir / "inbox").resolve()
        if not src.exists() or not src.resolve().is_relative_to(inbox):
            raise PermanentError(f"fichier introuvable dans data/inbox : {src}")
        with atomic_path(dest) as tmp_file:
            shutil.copyfile(src, tmp_file)
        video.title = video.title or src.stem

    digest = sha256_file(dest)
    original = s.scalar(select(Video).where(Video.sha256 == digest, Video.id != video.id))
    if original is not None:
        video.state = VideoState.DUPLICATE
        video.duplicate_of = original.id
        dest.unlink()
        return
    try:
        info = probe(dest)
    except subprocess.CalledProcessError as e:
        raise PermanentError(f"fichier vidéo illisible : {e}") from e
    video.sha256 = digest
    video.width, video.height = info.width, info.height
    video.fps, video.fps_str, video.duration_s = info.fps, info.fps_str, info.duration
```

- [ ] **Step 4 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/pipeline/test_ingest.py -q`
Expected : PASS (10 tests)

- [ ] **Step 5 : Vérifier un vrai téléchargement (manuel, réseau)**

Run :

```bash
docker compose run --rm test python -c "
from pathlib import Path; import tempfile
from clipfactory.pipeline.ingest import download
p, info = download('https://www.youtube.com/watch?v=kYNwdRnb4ks', Path(tempfile.mkdtemp()))
print(p.stat().st_size > 10_000_000, info['title'])"
```

Expected : `True 18 minutes pour Apprendre ce que j'ai Appris en 10 000 Heures sur Claude`

- [ ] **Step 6 : Commit**

```bash
git add clipfactory/pipeline/ingest.py tests/pipeline/test_ingest.py
git commit -m "feat(ingest): téléchargement ou import local, empreinte et doublons"
```

---

### Task 8 : Cerveau interchangeable

**Files :**
- Create : `clipfactory/brain/__init__.py` (vide), `clipfactory/brain/base.py`, `clipfactory/brain/claude_code.py`, `clipfactory/brain/anthropic_api.py`, `clipfactory/brain/factory.py`, `clipfactory/brain/service.py`, `clipfactory/brain/prompts.py`, `tests/brain/__init__.py` (vide), `tests/brain/test_claude_code.py`, `tests/brain/test_anthropic_api.py`, `tests/brain/test_service.py`
- Modify : `tests/helpers.py` (ajout de `FakeBrain`)

**Interfaces :**
- Consumes : `BrainCall`, `Task` (tâche 2) ; `QuotaExceeded`, `BrainError`, `PermanentError` (tâche 1) ; `Settings`.
- Produces :
  - `BrainResult(data: dict, model: str, duration_ms: int, input_tokens: int | None = None, output_tokens: int | None = None)` ;
  - le protocole `Brain`, avec les attributs `backend` et `model` et la méthode `complete_json(prompt: str, schema: dict) -> BrainResult` ;
  - `ClaudeCodeBrain(model, timeout_s=900)`, `parse_quota_reset(message, now) -> datetime | None`, `parse_cli_output(stdout, stderr, returncode, now) -> tuple[dict, dict]` ;
  - `AnthropicApiBrain(model, client=None, max_tokens=16000)` ;
  - `get_brain(settings) -> Brain` ;
  - `load_prompt(stage, version=None, prompts_dir=None) -> tuple[str, str]`, qui renvoie le texte et une version du type `"select/v1"` ;
  - `check_rate(s, limit_per_hour, now=None) -> None` ;
  - `ask_validated(s, task, brain, *, stage, prompt, prompt_version, model, limit_per_hour) -> BaseModel` : un appel, validation Pydantic, **une seule** nouvelle demande en renvoyant l'erreur, puis `PermanentError` ;
  - le helper de test `FakeBrain(responses)`, avec `.prompts` (la liste des prompts reçus).

- [ ] **Step 1 : Vérifier les options de `claude -p` dans l'image**

Run :

```bash
docker compose build test
docker compose run --rm test claude --help | grep -E -- "--(print|model|output-format|json-schema|tools|disallowedTools)"
```

Expected : les options `-p/--print`, `--model`, `--output-format`, `--json-schema` et `--tools` apparaissent.
- Si `--tools` n'existe pas, remplacer dans `ClaudeCodeBrain.command` la paire `"--tools", ""` par `"--disallowedTools", "Bash,Edit,Write,Read,Glob,Grep,WebFetch,WebSearch,NotebookEdit,Task"`.
- Si `--json-schema` n'existe pas, le retirer : `parse_cli_output` sait déjà extraire le JSON du texte de réponse.

Ensuite, avec le jeton de l'utilisateur, capturer une vraie réponse pour vérifier le format de sortie :

```bash
docker compose run --rm -e CLAUDE_CODE_OAUTH_TOKEN="$CLAUDE_CODE_OAUTH_TOKEN" test sh -c \
  'echo "Réponds {\"ok\": true}" | claude -p --model claude-opus-5-5 --output-format json --json-schema "{\"type\":\"object\",\"properties\":{\"ok\":{\"type\":\"boolean\"}},\"required\":[\"ok\"]}" --tools ""'
```

Expected : un objet JSON qui contient `"is_error": false` et `"structured_output": {"ok": true}`, ou `"result"` contenant ce JSON. Si les clés diffèrent, adapter `parse_cli_output` et ajouter un cas de test reprenant la sortie réelle.

- [ ] **Step 2 : Écrire les tests qui échouent**

Ajouter à `tests/helpers.py` :

```python
class FakeBrain:
    """Cerveau simulé : renvoie les réponses données dans l'ordre (une exception est levée telle quelle)."""
    backend = "fake"
    model = "fake-model"

    def __init__(self, responses):
        self.responses = list(responses)
        self.prompts = []

    def complete_json(self, prompt, schema):
        from clipfactory.brain.base import BrainResult

        self.prompts.append(prompt)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return BrainResult(data=r, model=self.model, duration_ms=5, input_tokens=100, output_tokens=50)
```

`tests/brain/test_claude_code.py` :

```python
import json
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from clipfactory.brain import claude_code
from clipfactory.brain.claude_code import ClaudeCodeBrain, parse_cli_output, parse_quota_reset
from clipfactory.errors import BrainError, QuotaExceeded

NOW = datetime(2026, 9, 30, 12, 0, tzinfo=timezone.utc)


def test_quota_reset_from_epoch():
    until = parse_quota_reset("Claude AI usage limit reached|1790000000", NOW)
    assert until == datetime.fromtimestamp(1790000000, tz=timezone.utc)


def test_quota_reset_generic_message_waits_one_hour():
    assert parse_quota_reset("You've hit your usage limit · resets 3pm", NOW) == NOW + timedelta(hours=1)


def test_no_quota_in_other_errors():
    assert parse_quota_reset("Invalid API key", NOW) is None


def test_parse_structured_output():
    out = json.dumps({"is_error": False, "structured_output": {"moments": []}, "result": "",
                      "usage": {"input_tokens": 10, "output_tokens": 3}})
    assert parse_cli_output(out, "", 0, NOW) == ({"moments": []}, {"input_tokens": 10, "output_tokens": 3})


def test_parse_json_in_text_result():
    out = json.dumps({"is_error": False, "result": "Voici :\n```json\n{\"a\": 1}\n```"})
    assert parse_cli_output(out, "", 0, NOW)[0] == {"a": 1}


def test_usage_limit_raises_quota():
    out = json.dumps({"is_error": True, "result": "Claude AI usage limit reached|1790000000"})
    with pytest.raises(QuotaExceeded) as e:
        parse_cli_output(out, "", 1, NOW)
    assert e.value.until.year == 2026


def test_crash_without_json_is_brain_error():
    with pytest.raises(BrainError, match="boom"):
        parse_cli_output("", "boom", 1, NOW)


def test_complete_json_runs_cli(monkeypatch):
    seen = {}

    def fake_run(cmd, input, capture_output, text, timeout):
        seen["cmd"], seen["input"] = cmd, input
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"is_error": False, "structured_output": {"x": 1}}), "")

    monkeypatch.setattr(claude_code.subprocess, "run", fake_run)
    r = ClaudeCodeBrain("claude-opus-5-5").complete_json("mon prompt", {"type": "object"})
    assert r.data == {"x": 1} and r.model == "claude-opus-5-5"
    assert seen["input"] == "mon prompt"
    assert seen["cmd"][:2] == ["claude", "-p"] and "--json-schema" in seen["cmd"]
```

`tests/brain/test_anthropic_api.py` :

```python
from types import SimpleNamespace

from clipfactory.brain.anthropic_api import AnthropicApiBrain


class FakeMessages:
    def __init__(self):
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", input={"moments": []})],
                               usage=SimpleNamespace(input_tokens=11, output_tokens=7))


def test_forces_tool_and_returns_input():
    client = SimpleNamespace(messages=FakeMessages())
    r = AnthropicApiBrain("claude-opus-5-5", client=client).complete_json("p", {"type": "object"})
    assert r.data == {"moments": []} and (r.input_tokens, r.output_tokens) == (11, 7)
    assert client.messages.kwargs["tool_choice"] == {"type": "tool", "name": "answer"}
    assert client.messages.kwargs["tools"][0]["input_schema"] == {"type": "object"}
```

`tests/brain/test_service.py` :

```python
from datetime import timedelta

import pytest
from pydantic import BaseModel

from clipfactory.brain.factory import get_brain
from clipfactory.brain.claude_code import ClaudeCodeBrain
from clipfactory.brain.prompts import load_prompt
from clipfactory.brain.service import ask_validated, check_rate
from clipfactory.db.models import BrainCall, TaskKind
from clipfactory.errors import PermanentError, QuotaExceeded
from clipfactory.queue import enqueue, utcnow
from clipfactory.settings import Settings
from tests.helpers import FakeBrain


class Answer(BaseModel):
    n: int


def ask(session, task, brain, limit=30):
    return ask_validated(session, task, brain, stage="select", prompt="P", prompt_version="select/v1",
                         model=Answer, limit_per_hour=limit)


def test_valid_answer_is_logged(session, video):
    task = enqueue(session, TaskKind.SELECT, video_id=video.id)
    assert ask(session, task, FakeBrain([{"n": 3}])).n == 3
    call = session.query(BrainCall).one()
    assert call.ok and call.stage == "select" and call.input_tokens == 100


def test_invalid_answer_is_retried_once_with_the_error(session, video):
    task = enqueue(session, TaskKind.SELECT, video_id=video.id)
    brain = FakeBrain([{"n": "trois"}, {"n": 3}])
    assert ask(session, task, brain).n == 3
    assert len(brain.prompts) == 2 and "invalide" in brain.prompts[1]


def test_invalid_twice_is_permanent(session, video):
    task = enqueue(session, TaskKind.SELECT, video_id=video.id)
    with pytest.raises(PermanentError):
        ask(session, task, FakeBrain([{"x": 1}, {"y": 2}]))


def test_rate_limit(session, video):
    old = utcnow() - timedelta(minutes=50)
    for _ in range(2):
        session.add(BrainCall(stage="select", backend="fake", model="m", prompt_version="v", duration_ms=1,
                              ok=True, created_at=old))
    session.flush()
    with pytest.raises(QuotaExceeded) as e:
        check_rate(session, limit_per_hour=2)
    assert abs((e.value.until - (old + timedelta(hours=1))).total_seconds()) < 1
    check_rate(session, limit_per_hour=3)


def test_load_prompt_latest_and_explicit(tmp_path):
    d = tmp_path / "select"
    d.mkdir()
    (d / "v1.md").write_text("un")
    (d / "v2.md").write_text("deux")
    (d / "v10.md").write_text("dix")
    assert load_prompt("select", prompts_dir=tmp_path) == ("dix", "select/v10")
    assert load_prompt("select", "v2", prompts_dir=tmp_path) == ("deux", "select/v2")


def test_factory():
    assert isinstance(get_brain(Settings(_env_file=None)), ClaudeCodeBrain)
```

- [ ] **Step 3 : Vérifier que les tests échouent**

Run : `docker compose run --rm test pytest tests/brain -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.brain.base'`

- [ ] **Step 4 : Implémenter**

`clipfactory/brain/base.py` :

```python
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass
class BrainResult:
    data: dict[str, Any]
    model: str
    duration_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None


class Brain(Protocol):
    backend: str
    model: str

    def complete_json(self, prompt: str, schema: dict[str, Any]) -> BrainResult: ...
```

`clipfactory/brain/claude_code.py` :

```python
"""Cerveau par défaut : Claude Code en mode non interactif (`claude -p`) avec l'abonnement de l'utilisateur.

Authentification : variable CLAUDE_CODE_OAUTH_TOKEN (générée par `claude setup-token`), dans .env.
Usage réservé à l'automatisation personnelle ; pour proposer l'outil à des tiers, utiliser AnthropicApiBrain.
"""
import json
import re
import subprocess
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from clipfactory.brain.base import BrainResult
from clipfactory.errors import BrainError, QuotaExceeded

_EPOCH_RE = re.compile(r"limit reached\|(\d{9,})", re.I)
_LIMIT_RE = re.compile(r"(usage|rate) limit|limit reached|out of (extra )?usage", re.I)


def parse_quota_reset(message: str, now: datetime) -> datetime | None:
    if m := _EPOCH_RE.search(message):
        return datetime.fromtimestamp(int(m.group(1)), tz=timezone.utc)
    if _LIMIT_RE.search(message):
        return now + timedelta(hours=1)  # heure de réinitialisation inconnue : on retente dans une heure
    return None


def _extract_json(text: str) -> dict[str, Any]:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise BrainError(f"pas de JSON dans la réponse : {text[:300]}")
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError as e:
        raise BrainError(f"JSON illisible : {e}") from e


def parse_cli_output(stdout: str, stderr: str, returncode: int, now: datetime) -> tuple[dict, dict]:
    try:
        out = json.loads(stdout) if stdout.strip() else None
    except json.JSONDecodeError:
        out = None
    if returncode != 0 or not isinstance(out, dict) or out.get("is_error"):
        message = " ".join(x for x in [(out or {}).get("result") if isinstance(out, dict) else stdout,
                                       stderr] if x).strip()
        if until := parse_quota_reset(message, now):
            raise QuotaExceeded(until, message[:500])
        raise BrainError(message[:2000] or f"claude a quitté avec le code {returncode}")
    data = out.get("structured_output")
    if data is None:
        data = _extract_json(out.get("result") or "")
    return data, out.get("usage") or {}


class ClaudeCodeBrain:
    backend = "claude_code"

    def __init__(self, model: str, timeout_s: int = 900):
        self.model = model
        self.timeout_s = timeout_s

    def command(self, schema: dict[str, Any]) -> list[str]:
        return ["claude", "-p", "--model", self.model, "--output-format", "json",
                "--json-schema", json.dumps(schema), "--tools", ""]

    def complete_json(self, prompt: str, schema: dict[str, Any]) -> BrainResult:
        t0 = time.monotonic()
        try:
            proc = subprocess.run(self.command(schema), input=prompt, capture_output=True, text=True,
                                  timeout=self.timeout_s)
        except subprocess.TimeoutExpired as e:
            raise BrainError(f"claude -p sans réponse après {self.timeout_s} s") from e
        data, usage = parse_cli_output(proc.stdout, proc.stderr, proc.returncode, datetime.now(timezone.utc))
        return BrainResult(data, self.model, int((time.monotonic() - t0) * 1000),
                           usage.get("input_tokens"), usage.get("output_tokens"))
```

`clipfactory/brain/anthropic_api.py` :

```python
"""Cerveau via l'API Anthropic (clé ANTHROPIC_API_KEY). Sortie structurée par un outil imposé."""
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from clipfactory.brain.base import BrainResult
from clipfactory.errors import BrainError, QuotaExceeded


class AnthropicApiBrain:
    backend = "anthropic_api"

    def __init__(self, model: str, client: Any = None, max_tokens: int = 16000):
        if client is None:
            import anthropic
            client = anthropic.Anthropic()
        self.model, self.client, self.max_tokens = model, client, max_tokens

    def complete_json(self, prompt: str, schema: dict[str, Any]) -> BrainResult:
        import anthropic

        t0 = time.monotonic()
        try:
            msg = self.client.messages.create(
                model=self.model, max_tokens=self.max_tokens,
                tools=[{"name": "answer", "description": "Renvoie la réponse structurée.", "input_schema": schema}],
                tool_choice={"type": "tool", "name": "answer"},
                messages=[{"role": "user", "content": prompt}])
        except anthropic.RateLimitError as e:
            raise QuotaExceeded(datetime.now(timezone.utc) + timedelta(minutes=1), str(e)) from e
        except (anthropic.APIConnectionError, anthropic.InternalServerError) as e:
            raise BrainError(str(e)) from e
        block = next((b for b in msg.content if b.type == "tool_use"), None)
        if block is None:
            raise BrainError("aucune sortie structurée dans la réponse")
        return BrainResult(dict(block.input), self.model, int((time.monotonic() - t0) * 1000),
                           msg.usage.input_tokens, msg.usage.output_tokens)
```

`clipfactory/brain/factory.py` :

```python
from clipfactory.brain.base import Brain
from clipfactory.settings import Settings


def get_brain(settings: Settings) -> Brain:
    if settings.brain_backend == "anthropic_api":
        from clipfactory.brain.anthropic_api import AnthropicApiBrain
        return AnthropicApiBrain(settings.brain_model)
    from clipfactory.brain.claude_code import ClaudeCodeBrain
    return ClaudeCodeBrain(settings.brain_model, settings.brain_timeout_s)
```

`clipfactory/brain/prompts.py` :

```python
"""Prompts versionnés : prompts/<étape>/v<N>.md ; la version est enregistrée sur chaque résultat."""
from pathlib import Path

from clipfactory.settings import get_settings


def load_prompt(stage: str, version: str | None = None, prompts_dir: Path | None = None) -> tuple[str, str]:
    d = (prompts_dir or get_settings().prompts_dir) / stage
    if version is None:
        path = max(d.glob("v*.md"), key=lambda p: int(p.stem[1:]))
    else:
        path = d / f"{version}.md"
    return path.read_text(encoding="utf-8"), f"{stage}/{path.stem}"
```

`clipfactory/brain/service.py` :

```python
"""Appels au cerveau depuis une tâche : débit maximum, journal brain_call, validation avec une seule relance."""
from datetime import datetime, timedelta

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.brain.base import Brain
from clipfactory.db.models import BrainCall, Task
from clipfactory.errors import PermanentError, QuotaExceeded
from clipfactory.queue import utcnow


def check_rate(s: Session, limit_per_hour: int, now: datetime | None = None) -> None:
    """Garde du quota pour l'usage interactif : au plus `limit_per_hour` appels sur une heure glissante."""
    now = now or utcnow()
    recent = s.scalars(select(BrainCall.created_at).where(BrainCall.created_at >= now - timedelta(hours=1))
                       .order_by(BrainCall.created_at)).all()
    if len(recent) >= limit_per_hour:
        raise QuotaExceeded(recent[0] + timedelta(hours=1), "débit maximum du cerveau atteint")


def _call(s: Session, task: Task, brain: Brain, stage: str, prompt: str, prompt_version: str,
          schema: dict) -> dict:
    try:
        r = brain.complete_json(prompt, schema)
    except Exception as e:
        s.add(BrainCall(task_id=task.id, stage=stage, backend=brain.backend, model=brain.model,
                        prompt_version=prompt_version, duration_ms=0, ok=False, error=str(e)[:2000]))
        s.flush()
        raise
    s.add(BrainCall(task_id=task.id, stage=stage, backend=brain.backend, model=r.model,
                    prompt_version=prompt_version, duration_ms=r.duration_ms, input_tokens=r.input_tokens,
                    output_tokens=r.output_tokens, ok=True))
    s.flush()
    return r.data


def ask_validated[M: BaseModel](s: Session, task: Task, brain: Brain, *, stage: str, prompt: str,
                                prompt_version: str, model: type[M], limit_per_hour: int) -> M:
    schema = model.model_json_schema()
    check_rate(s, limit_per_hour)
    data = _call(s, task, brain, stage, prompt, prompt_version, schema)
    try:
        return model.model_validate(data)
    except ValidationError as first:
        retry = (f"{prompt}\n\nTa réponse précédente était invalide :\n{first}\n"
                 "Renvoie une réponse complète qui respecte exactement le schéma demandé.")
        check_rate(s, limit_per_hour)
        data = _call(s, task, brain, stage, retry, prompt_version, schema)
        try:
            return model.model_validate(data)
        except ValidationError as second:
            raise PermanentError(f"réponse du cerveau invalide deux fois : {second}") from second
```

- [ ] **Step 5 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/brain -q`
Expected : PASS (15 tests)

- [ ] **Step 6 : Commit**

```bash
git add clipfactory/brain tests/brain tests/helpers.py
git commit -m "feat(brain): cerveau interchangeable (claude -p ou API), débit maximum et relance unique"
```

---

### Task 9 : Sélection des moments

**Files :**
- Create : `clipfactory/pipeline/select.py`, `prompts/select/v1.md`, `tests/pipeline/test_select.py`

**Interfaces :**
- Consumes :
  - `ask_validated`, `load_prompt`, `get_brain` (tâche 8) ;
  - `profile_config`, `ProfileRules` (tâche 3) ;
  - `load_transcript` (tâche 6) ;
  - `Moment`, `Clip`, `Video`, `VideoState` (tâche 2) ;
  - `video_dir`, `get_settings()`.
- Produces :
  - `MomentOut` et `SelectOut` (Pydantic) ;
  - `format_transcript(segments) -> str` ;
  - `chunk_segments(segments, max_s=2400, overlap_s=120) -> list[list[dict]]` ;
  - `snap_bounds(words, start, end, tol=0.3) -> tuple[int, int] | None` ;
  - `overlap_ratio(a0, a1, b0, b1) -> float` ;
  - `Candidate` (dataclass) et `retain(cands, rules) -> list[Candidate]` ;
  - le handler `select_moments(s, task, brain=None)`, qui crée les lignes `moment` (retenues ou non, avec la raison) et une `clip` en `analyzing` par moment retenu, ou passe la vidéo en `no_clips`.

- [ ] **Step 1 : Écrire les tests qui échouent**

`tests/pipeline/test_select.py` :

```python
import json

import pytest

from clipfactory.config import ProfileRules
from clipfactory.db.models import BrainCall, Clip, Moment, TaskKind, VideoState
from clipfactory.errors import PermanentError
from clipfactory.pipeline.select import (
    Candidate, chunk_segments, format_transcript, overlap_ratio, retain, select_moments, snap_bounds,
)
from clipfactory.queue import enqueue
from clipfactory.storage import video_dir
from tests.helpers import FakeBrain


def make_words(n=200, step=0.5):
    return [{"w": f" m{i}", "s": i * step, "e": i * step + 0.4, "p": 0.9} for i in range(n)]


def write_transcript(video, words, language="fr"):
    segs = [{"start": words[i]["s"], "end": words[min(i + 9, len(words) - 1)]["e"],
             "text": " ".join(w["w"].strip() for w in words[i:i + 10])} for i in range(0, len(words), 10)]
    d = video_dir(video.id)
    d.mkdir(parents=True, exist_ok=True)
    (d / "transcript.json").write_text(json.dumps({"language": language, "duration": 100.0,
                                                   "segments": segs, "words": words}))


def moment(start, end, score=8, flags=()):
    return {"start": start, "end": end, "score": score, "hook": "h", "reason": "r", "title_idea": "t",
            "flags": list(flags)}


def cand(start, end, score=8, flags=()):
    return Candidate(start, end, score, "h", "r", "t", list(flags))


def test_format_transcript():
    assert format_transcript([{"start": 1.0, "end": 2.5, "text": "Salut"}]) == "[1.0-2.5] Salut"


def test_chunk_segments_long_video():
    segs = [{"start": t, "end": t + 10, "text": "x"} for t in range(0, 10800, 10)]  # 3 h
    chunks = chunk_segments(segs)
    assert len(chunks) == 5
    for c in chunks:
        assert c[-1]["start"] - c[0]["start"] < 2400
    for a, b in zip(chunks, chunks[1:]):
        assert b[0]["start"] <= a[-1]["start"] - 110  # ~2 min de recouvrement
    assert {s["start"] for c in chunks for s in c} == {s["start"] for s in segs}


def test_chunk_segments_short_video_is_one_chunk():
    segs = [{"start": 0, "end": 5, "text": "a"}, {"start": 5, "end": 9, "text": "b"}]
    assert chunk_segments(segs) == [segs]
    assert chunk_segments([]) == []


def test_snap_bounds():
    words = make_words()
    assert snap_bounds(words, 10.1, 45.3) == (20, 90)  # début du mot 20 (10.0), fin du mot 90 (45.4)
    assert snap_bounds(words, 10.5, 45.4) == (21, 90)
    sparse = [{"w": " a", "s": 0.0, "e": 0.4, "p": 1}, {"w": " b", "s": 5.0, "e": 5.4, "p": 1},
              {"w": " c", "s": 30.0, "e": 30.4, "p": 1}]
    assert snap_bounds(sparse, 2.5, 30.4) is None       # début à plus de 0.3 s de tout mot (dans un silence)
    assert snap_bounds(sparse, 5.1, 30.3) == (1, 2)
    assert snap_bounds(words, 45.0, 10.0) is None       # fin avant début
    assert snap_bounds(words, 500.0, 520.0) is None     # au-delà de la vidéo


def test_overlap_ratio():
    assert overlap_ratio(0, 10, 5, 30) == 0.5
    assert overlap_ratio(0, 10, 20, 30) == 0


def test_retain_filters_and_caps():
    rules = ProfileRules(min_duration_s=20, max_duration_s=90, min_score=7, max_clips=2)
    cs = [cand(0, 30, 9), cand(40, 50, 9), cand(60, 100, 6), cand(100, 140, 8, ["sponsor"]),
          cand(150, 190, 8), cand(200, 240, 7.5)]
    kept = retain(cs, rules)
    assert [(c.start, c.score) for c in kept] == [(0, 9), (150, 8)]
    assert [c.rejection for c in cs] == [None, "duration", "score", "flag", None, "cap"]


def test_overlapping_duplicates_are_dropped():
    cs = [cand(100, 140, 8), cand(101, 141, 8.5)]  # le même moment vu dans deux fenêtres
    kept = retain(cs, ProfileRules())
    assert len(kept) == 1 and kept[0].score == 8.5 and cs[0].rejection == "overlap"


def run(session, video, brain):
    select_moments(session, enqueue(session, TaskKind.SELECT, video_id=video.id), brain=brain)


def test_select_creates_moments_and_clips(session, video, data_dir):
    write_transcript(video, make_words())
    brain = FakeBrain([{"moments": [moment(10.1, 45.3, 9), moment(50.0, 80.4, 5)]}])
    run(session, video, brain)
    moments = session.query(Moment).order_by(Moment.start_s).all()
    assert [(m.selected, m.rejection_reason) for m in moments] == [(True, None), (False, "score")]
    assert moments[0].prompt_version == "select/v1"
    clip = session.query(Clip).one()
    assert (clip.start_s, clip.end_s, clip.state) == (10.0, 45.4, "analyzing")
    assert session.query(BrainCall).count() == 1
    assert "m20" in brain.prompts[0] and "fr" in brain.prompts[0]


def test_select_without_words_gives_no_clips(session, video, data_dir):
    d = video_dir(video.id)
    d.mkdir(parents=True)
    (d / "transcript.json").write_text(json.dumps({"language": "en", "duration": 30.0, "segments": [], "words": []}))
    brain = FakeBrain([])
    run(session, video, brain)
    assert video.state == VideoState.NO_CLIPS and brain.prompts == []


def test_no_selected_moment_gives_no_clips(session, video, data_dir):
    write_transcript(video, make_words())
    run(session, video, FakeBrain([{"moments": [moment(10.1, 45.3, 3)]}]))
    assert video.state == VideoState.NO_CLIPS and session.query(Clip).count() == 0


def test_invalid_bounds_are_rejected_not_fatal(session, video, data_dir):
    write_transcript(video, make_words())
    run(session, video, FakeBrain([{"moments": [moment(45.0, 10.0), moment(500, 530), moment(10.1, 45.3)]}]))
    reasons = sorted(str(m.rejection_reason) for m in session.query(Moment))
    assert reasons == ["None", "bounds_not_on_words", "bounds_not_on_words"]
    assert session.query(Clip).count() == 1


def test_invalid_response_twice_is_permanent(session, video, data_dir):
    write_transcript(video, make_words())
    with pytest.raises(PermanentError):
        run(session, video, FakeBrain([{"oops": 1}, {"oops": 2}]))
```

- [ ] **Step 2 : Vérifier que les tests échouent**

Run : `docker compose run --rm test pytest tests/pipeline/test_select.py -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.pipeline.select'`

- [ ] **Step 3 : Écrire le prompt**

`prompts/select/v1.md` :

```markdown
Tu es un monteur expert en clips courts viraux (TikTok, YouTube Shorts, Instagram Reels).

Voici la transcription horodatée d'une vidéo, ou d'une partie de vidéo (langue : $language).
Chaque ligne : [début-fin en secondes] texte.

Trouve les moments qui feraient les meilleurs clips autonomes. Un bon moment :
- accroche dès les 3 premières secondes (question, affirmation forte, contre-pied, situation intrigante) ;
- se comprend sans le reste de la vidéo ;
- se termine sur une chute, une réponse ou une réaction ;
- dure entre $min_duration et $max_duration secondes ;
- commence au début d'une phrase et finit à la fin d'une phrase.

Pour chaque moment, donne :
- start, end : en secondes, repris des horodatages de la transcription ;
- score : de 0 à 10, 10 = très fortes chances de bien performer. Sois exigeant : la plupart des moments valent moins de 7 ;
- hook : la phrase d'accroche telle qu'elle est prononcée ;
- reason : pourquoi ce moment fonctionne, en une phrase ;
- title_idea : un titre court et percutant pour le bandeau du clip, dans la langue de la vidéo ($language), 60 caractères au maximum ;
- flags : "sponsor" si c'est un passage sponsorisé ou publicitaire ; "sensitive" s'il aborde la drogue, une maladie grave, la violence, la sexualité explicite, ou s'il incite à enfreindre la loi. Sinon, liste vide.

Propose au plus $max_candidates moments, sans chevauchement important entre eux, du meilleur au moins bon.
S'il n'y a aucun bon moment, renvoie une liste vide.

Transcription :
$transcript
```

- [ ] **Step 4 : Implémenter**

`clipfactory/pipeline/select.py` :

```python
"""Étape select : le cerveau propose des moments notés ; on garde ceux qui passent les règles du profil."""
from dataclasses import dataclass, field
from string import Template

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from clipfactory.brain.base import Brain
from clipfactory.brain.factory import get_brain
from clipfactory.brain.prompts import load_prompt
from clipfactory.brain.service import ask_validated
from clipfactory.config import ProfileRules, profile_config
from clipfactory.db.models import Clip, ClipState, Moment, Task, Video, VideoState
from clipfactory.pipeline.words import Word, load_transcript
from clipfactory.settings import get_settings
from clipfactory.storage import video_dir

MAX_OVERLAP = 0.2


class MomentOut(BaseModel):
    start: float
    end: float
    score: float = Field(ge=0, le=10)
    hook: str
    reason: str
    title_idea: str
    flags: list[str] = []


class SelectOut(BaseModel):
    moments: list[MomentOut]


@dataclass
class Candidate:
    start: float
    end: float
    score: float
    hook: str
    reason: str
    title_idea: str
    flags: list[str] = field(default_factory=list)
    rejection: str | None = None


def format_transcript(segments: list[dict]) -> str:
    return "\n".join(f"[{s['start']:.1f}-{s['end']:.1f}] {s['text']}" for s in segments)


def chunk_segments(segments: list[dict], max_s: float = 2400, overlap_s: float = 120) -> list[list[dict]]:
    """Fenêtres de 40 min avec 2 min de recouvrement : un moment à cheval reste trouvable."""
    if not segments:
        return []
    chunks, start, last = [], segments[0]["start"], segments[-1]["start"]
    while True:
        chunks.append([s for s in segments if start <= s["start"] < start + max_s])
        if start + max_s > last:
            return chunks
        start += max_s - overlap_s


def snap_bounds(words: list[Word], start: float, end: float, tol: float = 0.3) -> tuple[int, int] | None:
    """Indices du premier et du dernier mot, si les bornes tombent sur des mots existants."""
    if not words or end <= start:
        return None
    i0 = min(range(len(words)), key=lambda i: abs(words[i]["s"] - start))
    i1 = min(range(len(words)), key=lambda i: abs(words[i]["e"] - end))
    if abs(words[i0]["s"] - start) > tol or abs(words[i1]["e"] - end) > tol or i1 <= i0:
        return None
    return i0, i1


def overlap_ratio(a0: float, a1: float, b0: float, b1: float) -> float:
    inter = max(0.0, min(a1, b1) - max(a0, b0))
    return inter / max(1e-9, min(a1 - a0, b1 - b0))


def retain(cands: list[Candidate], rules: ProfileRules) -> list[Candidate]:
    """Applique durée, note et drapeaux, puis garde les meilleurs sans chevauchement, dans la limite du plafond."""
    for c in cands:
        if c.rejection:
            continue
        duration = c.end - c.start
        if not rules.min_duration_s <= duration <= rules.max_duration_s:
            c.rejection = "duration"
        elif c.score < rules.min_score:
            c.rejection = "score"
        elif set(c.flags) & set(rules.excluded_flags):
            c.rejection = "flag"
    selected: list[Candidate] = []
    for c in sorted((c for c in cands if not c.rejection), key=lambda c: -c.score):
        if any(overlap_ratio(c.start, c.end, o.start, o.end) > MAX_OVERLAP for o in selected):
            c.rejection = "overlap"
        elif len(selected) >= rules.max_clips:
            c.rejection = "cap"
        else:
            selected.append(c)
    return selected


def select_moments(s: Session, task: Task, brain: Brain | None = None) -> None:
    settings = get_settings()
    video = s.get(Video, task.video_id)
    transcript = load_transcript(video_dir(video.id) / "transcript.json")
    words: list[Word] = transcript["words"]
    rules = profile_config(s, video.profile_id).rules
    template, version = load_prompt("select")
    cands: list[Candidate] = []
    for chunk in chunk_segments(transcript["segments"]):
        brain = brain or get_brain(settings)
        prompt = Template(template).safe_substitute(
            language=transcript["language"], min_duration=int(rules.min_duration_s),
            max_duration=int(rules.max_duration_s), max_candidates=rules.max_clips * 2,
            transcript=format_transcript(chunk))
        out = ask_validated(s, task, brain, stage="select", prompt=prompt, prompt_version=version,
                            model=SelectOut, limit_per_hour=settings.brain_max_calls_per_hour)
        for m in out.moments:
            c = Candidate(m.start, m.end, m.score, m.hook, m.reason, m.title_idea, m.flags)
            if (snapped := snap_bounds(words, m.start, m.end)) is None:
                c.rejection = "bounds_not_on_words"
            else:
                c.start, c.end = words[snapped[0]]["s"], words[snapped[1]]["e"]
            cands.append(c)
    selected = retain(cands, rules)
    for c in cands:
        row = Moment(video_id=video.id, start_s=c.start, end_s=c.end, score=c.score, hook=c.hook,
                     reason=c.reason, title_idea=c.title_idea, flags=c.flags, selected=c in selected,
                     rejection_reason=c.rejection, prompt_version=version)
        s.add(row)
        if c in selected:
            s.add(Clip(video_id=video.id, moment=row, start_s=c.start, end_s=c.end, state=ClipState.ANALYZING))
    if not selected:
        video.state = VideoState.NO_CLIPS
    s.flush()
```

Note : la comparaison `c in selected` s'appuie sur l'égalité des dataclasses. Deux candidats identiques en tout point seraient confondus, ce qui est sans effet ici : le second aurait de toute façon été écarté pour chevauchement.

- [ ] **Step 5 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/pipeline/test_select.py -q`
Expected : PASS (12 tests)

- [ ] **Step 6 : Commit**

```bash
git add clipfactory/pipeline/select.py prompts/select tests/pipeline/test_select.py
git commit -m "feat(select): sélection des moments notés, règles du profil et découpage des longues vidéos"
```

---

### Task 10 : Métadonnées par plateforme

**Files :**
- Create : `clipfactory/pipeline/metadata.py`, `prompts/metadata/v1.md`, `tests/pipeline/test_metadata.py`

**Interfaces :**
- Consumes :
  - `ask_validated`, `load_prompt`, `get_brain` (tâche 8) ;
  - `profile_config`, `load_platforms`, `PlatformLimits`, `ProfileRules` (tâche 3) ;
  - `load_transcript`, `words_between` (tâche 6) ;
  - `Clip`, `ClipMetadata`, `ClipState` (tâche 2).
- Produces :
  - `PlatformMetaOut(title: str | None, description: str, hashtags: list[str])`, `ClipMetaOut`, `MetadataOut` ;
  - `normalize_hashtag(tag) -> str | None` ;
  - `merge_hashtags(required, generated) -> list[str]` ;
  - `truncate(text, limit) -> str` ;
  - `finalize(meta, limits, rules) -> PlatformMetaOut` ;
  - le handler `write_metadata(s, task, brain=None)`. Il traite les clips de `payload["clip_ids"]` s'ils sont fournis, sinon tous les clips de la vidéo qui ne sont pas rejetés. Il ne touche jamais une ligne `edited`.

- [ ] **Step 1 : Écrire les tests qui échouent**

`tests/pipeline/test_metadata.py` :

```python
import json

from clipfactory.config import PlatformLimits, ProfileRules
from clipfactory.db.models import Clip, ClipMetadata, Moment, TaskKind
from clipfactory.pipeline.metadata import (
    PlatformMetaOut, finalize, merge_hashtags, normalize_hashtag, truncate, write_metadata,
)
from clipfactory.queue import enqueue
from clipfactory.storage import video_dir
from tests.helpers import FakeBrain

YT = PlatformLimits(has_title=True, max_title=100, max_description=5000, max_hashtags=3, hashtags_in_description=True)
TT = PlatformLimits(has_title=False, max_title=None, max_description=120, max_hashtags=5, hashtags_in_description=True)


def test_normalize_hashtag():
    assert normalize_hashtag("claude ia") == "#claudeia"
    assert normalize_hashtag("#Productivité!") == "#Productivité"
    assert normalize_hashtag("###") is None


def test_merge_hashtags_required_first_no_duplicates():
    assert merge_hashtags(["#ad", "clipping"], ["#IA", "#AD", "#Claude"]) == ["#ad", "#clipping", "#IA", "#Claude"]


def test_truncate_on_word_boundary():
    assert truncate("court", 10) == "court"
    assert truncate("un deux trois quatre", 12) == "un deux…"
    assert len(truncate("x" * 50, 10)) == 10


def test_finalize_youtube():
    meta = PlatformMetaOut(title="T" * 150, description="Regarde jusqu'à la fin", hashtags=["#a", "#b", "#c", "#d"])
    out = finalize(meta, YT, ProfileRules(required_hashtags=["#ad"]))
    assert len(out.title) <= 100
    assert out.hashtags == ["#ad", "#a", "#b"]
    assert out.description.endswith("#ad #a #b")


def test_finalize_tiktok_has_no_title_and_keeps_required_parts():
    rules = ProfileRules(required_hashtags=["#partenaire"], required_mentions=["@createur"],
                         caption_suffix="Lien en bio")
    meta = PlatformMetaOut(title="ignoré", description="mot " * 100, hashtags=["#x"])
    out = finalize(meta, TT, rules)
    assert out.title is None and len(out.description) <= 120
    assert "@createur" in out.description and "Lien en bio" in out.description
    assert out.description.endswith("#partenaire #x")


def add_clip(session, video, start, end, title="Titre"):
    m = Moment(video_id=video.id, start_s=start, end_s=end, score=8, hook="accroche", reason="r",
               title_idea=title, flags=[], selected=True, prompt_version="select/v1")
    c = Clip(video_id=video.id, moment=m, start_s=start, end_s=end)
    session.add(c)
    session.flush()
    return c


def setup_transcript(video):
    words = [{"w": f" m{i}", "s": i * 0.5, "e": i * 0.5 + 0.4, "p": 0.9} for i in range(200)]
    d = video_dir(video.id)
    d.mkdir(parents=True, exist_ok=True)
    (d / "transcript.json").write_text(json.dumps({"language": "fr", "duration": 100, "segments": [], "words": words}))


def plat(title="Un titre", desc="Une légende", tags=("#ia",)):
    return {"title": title, "description": desc, "hashtags": list(tags)}


def test_write_metadata_for_each_platform(session, video, data_dir):
    setup_transcript(video)
    c = add_clip(session, video, 10.0, 40.4)
    brain = FakeBrain([{"clips": [{"clip_id": c.id, "tiktok": plat(), "youtube": plat(), "instagram": plat()}]}])
    write_metadata(session, enqueue(session, TaskKind.METADATA, video_id=video.id), brain=brain)
    rows = {r.platform: r for r in session.query(ClipMetadata)}
    assert set(rows) == {"tiktok", "youtube", "instagram"}
    assert rows["youtube"].title == "Un titre" and rows["tiktok"].title is None
    assert rows["tiktok"].prompt_version == "metadata/v1"
    assert "m20" in brain.prompts[0]  # le texte du clip est transmis


def test_missing_clip_falls_back_to_title_idea(session, video, data_dir):
    setup_transcript(video)
    c = add_clip(session, video, 10.0, 40.4, title="Idée de titre")
    write_metadata(session, enqueue(session, TaskKind.METADATA, video_id=video.id), brain=FakeBrain([{"clips": []}]))
    yt = session.query(ClipMetadata).filter_by(clip_id=c.id, platform="youtube").one()
    assert yt.title == "Idée de titre" and yt.description == "accroche"


def test_edited_rows_are_kept_and_payload_limits_clips(session, video, data_dir):
    setup_transcript(video)
    c1, c2 = add_clip(session, video, 10.0, 40.4), add_clip(session, video, 50.0, 80.4)
    session.add(ClipMetadata(clip_id=c1.id, platform="youtube", title="à la main", description="d",
                             hashtags=[], edited=True))
    session.flush()
    brain = FakeBrain([{"clips": [{"clip_id": c1.id, "youtube": plat(title="nouveau")}]}])
    write_metadata(session, enqueue(session, TaskKind.METADATA, video_id=video.id, payload={"clip_ids": [c1.id]}),
                   brain=brain)
    assert session.query(ClipMetadata).filter_by(clip_id=c1.id, platform="youtube").one().title == "à la main"
    assert session.query(ClipMetadata).filter_by(clip_id=c2.id).count() == 0
```

- [ ] **Step 2 : Vérifier que les tests échouent**

Run : `docker compose run --rm test pytest tests/pipeline/test_metadata.py -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.pipeline.metadata'`

- [ ] **Step 3 : Écrire le prompt**

`prompts/metadata/v1.md` :

```markdown
Tu écris les textes de publication de clips courts, dans la langue de la vidéo ($language).

Pour chaque clip ci-dessous et pour chaque plateforme demandée ($platforms), écris :
- title : un titre accrocheur, uniquement si la plateforme a un titre séparé (sinon null) ;
- description : une légende qui donne envie de regarder jusqu'au bout sans révéler la chute, avec un appel à l'action discret ;
- hashtags : de 3 à 8 hashtags pertinents, du plus spécifique au plus large, sans espace, commençant par #.

Adapte le ton à chaque plateforme : TikTok direct et familier ; YouTube Shorts un titre riche en mots-clés que les gens cherchent ; Instagram une légende plus soignée.
Limites à respecter, en caractères : $limits
N'invente aucun fait absent du clip. N'utilise pas de hashtags trompeurs.

Clips (JSON) :
$clips
```

- [ ] **Step 4 : Implémenter**

`clipfactory/pipeline/metadata.py` :

```python
"""Étape metadata : titre, légende et hashtags par plateforme ; les éléments imposés sont ajoutés sans le cerveau."""
import json
import re
from string import Template

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.brain.base import Brain
from clipfactory.brain.factory import get_brain
from clipfactory.brain.prompts import load_prompt
from clipfactory.brain.service import ask_validated
from clipfactory.config import PlatformLimits, ProfileRules, load_platforms, profile_config
from clipfactory.db.models import Clip, ClipMetadata, ClipState, Task, Video
from clipfactory.pipeline.words import load_transcript, words_between
from clipfactory.settings import get_settings
from clipfactory.storage import video_dir


class PlatformMetaOut(BaseModel):
    title: str | None = None
    description: str
    hashtags: list[str] = []


class ClipMetaOut(BaseModel):
    clip_id: int
    tiktok: PlatformMetaOut | None = None
    youtube: PlatformMetaOut | None = None
    instagram: PlatformMetaOut | None = None


class MetadataOut(BaseModel):
    clips: list[ClipMetaOut]


def normalize_hashtag(tag: str) -> str | None:
    body = re.sub(r"\W", "", tag.lstrip("#"))
    return f"#{body}" if body else None


def merge_hashtags(required: list[str], generated: list[str]) -> list[str]:
    out, seen = [], set()
    for raw in [*required, *generated]:
        tag = normalize_hashtag(raw)
        if tag and tag.lower() not in seen:
            seen.add(tag.lower())
            out.append(tag)
    return out


def truncate(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) <= limit:
        return text
    cut = text[:limit - 1]
    if " " in cut:
        cut = cut[:cut.rfind(" ")]
    return cut.rstrip() + "…"


def finalize(meta: PlatformMetaOut, limits: PlatformLimits, rules: ProfileRules) -> PlatformMetaOut:
    """Ajoute hashtags, mentions et suffixe imposés, puis tronque le texte généré (jamais les éléments imposés)."""
    tags = merge_hashtags(rules.required_hashtags, meta.hashtags)[:limits.max_hashtags]
    required_lines = [" ".join(rules.required_mentions), rules.caption_suffix]
    if limits.hashtags_in_description:
        required_lines.append(" ".join(tags))
    required = "\n".join(x for x in required_lines if x)
    room = limits.max_description - (len(required) + 1 if required else 0)
    body = truncate(meta.description, max(room, 0))
    description = "\n".join(x for x in [body, required] if x)
    title = truncate(meta.title, limits.max_title) if limits.has_title and meta.title and limits.max_title else None
    return PlatformMetaOut(title=title, description=description, hashtags=tags)


def write_metadata(s: Session, task: Task, brain: Brain | None = None) -> None:
    settings = get_settings()
    video = s.get(Video, task.video_id)
    profile = profile_config(s, video.profile_id)
    limits = load_platforms(settings.config_dir)
    query = select(Clip).where(Clip.video_id == video.id,
                               Clip.state.not_in([ClipState.REJECTED, ClipState.AUTO_REJECTED]))
    if ids := task.payload.get("clip_ids"):
        query = query.where(Clip.id.in_(ids))
    clips = s.scalars(query.order_by(Clip.id)).all()
    if not clips:
        return
    words = load_transcript(video_dir(video.id) / "transcript.json")["words"]
    items = [{"clip_id": c.id, "duration_s": round(c.end_s - c.start_s, 1), "title_idea": c.moment.title_idea,
              "hook": c.moment.hook, "text": " ".join(w["w"].strip() for w in words_between(words, c.start_s, c.end_s))}
             for c in clips]
    template, version = load_prompt("metadata")
    prompt = Template(template).safe_substitute(
        language=video.language or "la langue du clip", platforms=", ".join(profile.platforms),
        limits=json.dumps({p: limits[p].model_dump() for p in profile.platforms}, ensure_ascii=False),
        clips=json.dumps(items, ensure_ascii=False, indent=1))
    out = ask_validated(s, task, brain or get_brain(settings), stage="metadata", prompt=prompt,
                        prompt_version=version, model=MetadataOut, limit_per_hour=settings.brain_max_calls_per_hour)
    by_clip = {c.clip_id: c for c in out.clips}
    for clip in clips:
        answer = by_clip.get(clip.id)
        for platform in profile.platforms:
            meta = getattr(answer, platform, None) if answer else None
            if meta is None:  # repli déterministe si le cerveau a oublié ce clip ou cette plateforme
                meta = PlatformMetaOut(title=clip.moment.title_idea, description=clip.moment.hook, hashtags=[])
            final = finalize(meta, limits[platform], profile.rules)
            row = s.scalar(select(ClipMetadata).where(ClipMetadata.clip_id == clip.id,
                                                      ClipMetadata.platform == platform))
            if row is not None and row.edited:
                continue
            row = row or ClipMetadata(clip_id=clip.id, platform=platform)
            row.title, row.description, row.hashtags = final.title, final.description, final.hashtags
            row.prompt_version = version
            s.add(row)
    s.flush()
```

- [ ] **Step 5 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/pipeline/test_metadata.py -q`
Expected : PASS (8 tests)

Si `test_write_metadata_for_each_platform` échoue sur les limites : la fixture `data_dir` ne change pas `config_dir`, qui vaut `/app/config` dans le conteneur ; c'est bien le vrai `config/platforms.yaml` de la tâche 3 qui est lu.

- [ ] **Step 6 : Commit**

```bash
git add clipfactory/pipeline/metadata.py prompts/metadata tests/pipeline/test_metadata.py
git commit -m "feat(metadata): titres, légendes et hashtags par plateforme avec éléments imposés"
```

---

### Task 11 : Ajustement des bornes au silence

**Files :**
- Create : `clipfactory/pipeline/refine.py`, `tests/pipeline/test_refine.py`

**Interfaces :**
- Consumes : `read_audio` (tâche 6), `load_transcript`, `Word` (tâche 6), `Clip` (tâche 2), `video_dir`.
- Produces :
  - `quietest_time(audio, sr, t0, lo, hi, fps) -> float`, où `audio` commence à `t0` secondes ;
  - `cut_windows(words, i0, i1, duration) -> tuple[tuple[float, float], tuple[float, float]]` ;
  - le handler `refine(s, task)`, qui réécrit `clip.start_s` et `clip.end_s`, alignés sur des images.

- [ ] **Step 1 : Écrire les tests qui échouent**

`tests/pipeline/test_refine.py` :

```python
import json

import numpy as np

from clipfactory.db.models import Clip, Moment, TaskKind
from clipfactory.pipeline.refine import cut_windows, quietest_time, refine
from clipfactory.queue import enqueue
from clipfactory.storage import video_dir
from tests.helpers import make_test_video

SR = 16000


def tone_with_silence(total_s, silence):
    t = np.arange(int(total_s * SR)) / SR
    a = 0.5 * np.sin(2 * np.pi * 440 * t).astype(np.float32)
    a[int(silence[0] * SR):int(silence[1] * SR)] = 0
    return a


def test_quietest_time_picks_silence_on_a_frame():
    audio = tone_with_silence(3.0, (1.00, 1.12))
    t = quietest_time(audio, SR, t0=0.0, lo=0.90, hi=1.20, fps=25)
    assert 1.0 < t < 1.12 and abs(t * 25 - round(t * 25)) < 1e-9


def test_quietest_time_with_offset_audio():
    audio = tone_with_silence(1.0, (0.40, 0.52))  # extrait qui commence à t0 = 10 s
    assert 10.40 < quietest_time(audio, SR, t0=10.0, lo=10.2, hi=10.7, fps=25) < 10.52


def words():
    return [{"w": " a", "s": 0.2, "e": 0.98, "p": 1}, {"w": " b", "s": 1.14, "e": 2.0, "p": 1},
            {"w": " c", "s": 2.02, "e": 2.6, "p": 1}, {"w": " d", "s": 3.2, "e": 3.6, "p": 1}]


def test_cut_windows_respect_neighbours():
    (a0, a1), (b0, b1) = cut_windows(words(), 1, 2, duration=4.0)
    assert (a0, a1) == (0.93, 1.16)           # du mot précédent (0.98 - 0.05) au début du mot (+0.02)
    assert (round(b0, 2), round(b1, 2)) == (2.55, 3.0)  # fin du mot - 0.05 jusqu'à 0.4 s après


def test_cut_windows_clamped_to_video():
    (a0, _), (_, b1) = cut_windows(words(), 0, 3, duration=3.7)
    assert a0 == 0.0 and b1 == 3.7


def test_refine_handler_cuts_in_silence(session, video, data_dir):
    src = make_test_video(video_dir(video.id) / "source.mp4", seconds=4,
                          audio_filter="volume=enable='between(t,1.0,1.12)':volume=0")
    assert src.exists()
    video.fps, video.duration_s = 25.0, 4.0
    (video_dir(video.id) / "transcript.json").write_text(json.dumps({"words": words()}))
    m = Moment(video_id=video.id, start_s=1.14, end_s=2.6, score=8, hook="", reason="", title_idea="",
               flags=[], selected=True, prompt_version="select/v1")
    clip = Clip(video_id=video.id, moment=m, start_s=1.14, end_s=2.6)
    session.add(clip)
    session.flush()
    refine(session, enqueue(session, TaskKind.REFINE, clip_id=clip.id))
    assert 1.0 < clip.start_s < 1.14
    assert 2.55 <= clip.end_s <= 3.0
```

- [ ] **Step 2 : Vérifier que les tests échouent**

Run : `docker compose run --rm test pytest tests/pipeline/test_refine.py -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.pipeline.refine'`

- [ ] **Step 3 : Implémenter**

`clipfactory/pipeline/refine.py` :

```python
"""Étape refine : coupe au point le plus silencieux entre le mot voisin et le mot du clip, alignée sur une image."""
import math

import numpy as np
from sqlalchemy.orm import Session

from clipfactory.db.models import Clip, Task
from clipfactory.media import read_audio
from clipfactory.pipeline.words import Word, load_transcript
from clipfactory.storage import video_dir

SR = 16000
HALF_WINDOW_S = 0.02  # fenêtre d'énergie de 40 ms


def quietest_time(audio: np.ndarray, sr: int, t0: float, lo: float, hi: float, fps: float) -> float:
    best, best_t = None, round(lo * fps) / fps
    half = int(HALF_WINDOW_S * sr)
    for k in range(math.ceil(lo * fps - 1e-9), math.floor(hi * fps + 1e-9) + 1):
        t = k / fps
        c = int(round((t - t0) * sr))
        seg = audio[max(0, c - half):c + half]
        if len(seg) == 0:
            continue
        energy = float(np.mean(seg ** 2))
        if best is None or energy < best:
            best, best_t = energy, t
    return best_t


def cut_windows(words: list[Word], i0: int, i1: int, duration: float) -> tuple[tuple[float, float], tuple[float, float]]:
    first, last = words[i0], words[i1]
    lo = first["s"] - 0.3
    if i0 > 0:
        lo = max(lo, words[i0 - 1]["e"] - 0.05)
    hi = last["e"] + 0.4
    if i1 + 1 < len(words):
        hi = min(hi, words[i1 + 1]["s"] + 0.05)
    return (max(0.0, round(lo, 3)), round(first["s"] + 0.02, 3)), (round(last["e"] - 0.05, 3), min(duration, round(hi, 3)))


def refine(s: Session, task: Task) -> None:
    clip = s.get(Clip, task.clip_id)
    video = clip.video
    words = load_transcript(video_dir(video.id) / "transcript.json")["words"]
    i0 = min(range(len(words)), key=lambda i: abs(words[i]["s"] - clip.start_s))
    i1 = min(range(len(words)), key=lambda i: abs(words[i]["e"] - clip.end_s))
    (a0, a1), (b0, b1) = cut_windows(words, i0, i1, video.duration_s)
    src = video_dir(video.id) / "source.mp4"
    clip.start_s = quietest_time(read_audio(src, a0, a1 + 0.05, SR), SR, a0, a0, a1, video.fps)
    clip.end_s = quietest_time(read_audio(src, b0, b1 + 0.05, SR), SR, b0, b0, b1, video.fps)
```

- [ ] **Step 4 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/pipeline/test_refine.py -q`
Expected : PASS (5 tests)

- [ ] **Step 5 : Commit**

```bash
git add clipfactory/pipeline/refine.py tests/pipeline/test_refine.py
git commit -m "feat(refine): coupe des clips au point le plus silencieux"
```

---

### Task 12 : Détection des coupes

**Files :**
- Create : `clipfactory/pipeline/analyze/__init__.py` (vide), `clipfactory/pipeline/analyze/cuts.py`, `tests/pipeline/analyze/__init__.py` (vide), `tests/pipeline/analyze/test_cuts.py`

**Interfaces :**
- Produces : `detect_shots(frames: np.ndarray, hist_thresh=0.55, diff_min=18.0, diff_ratio=3.0, min_len=6) -> list[tuple[int, int]]`, qui renvoie des plans `[a, b)` consécutifs couvrant toutes les images.

- [ ] **Step 1 : Écrire le test qui échoue**

`tests/pipeline/analyze/test_cuts.py` :

```python
import numpy as np

from clipfactory.pipeline.analyze.cuts import detect_shots


def blocks(seed, h=360, w=640):
    """Image en gros pavés gris aléatoires : même histogramme d'une graine à l'autre, pixels très différents."""
    grid = np.random.default_rng(seed).integers(0, 256, (6, 8), dtype=np.uint8)
    gray = np.kron(grid, np.ones((h // 6, w // 8), np.uint8))
    return np.repeat(gray[:, :, None], 3, axis=2)


def solid(bgr, n, h=36, w=64):
    return np.tile(np.array(bgr, np.uint8), (n, h, w, 1))


def test_cut_between_same_colored_shots():
    frames = np.stack([blocks(1)] * 20 + [blocks(2)] * 20)
    assert detect_shots(frames) == [(0, 20), (20, 40)]


def test_cut_on_color_change():
    frames = np.concatenate([solid((0, 0, 255), 10), solid((255, 0, 0), 10)])
    assert detect_shots(frames) == [(0, 10), (10, 20)]


def test_slow_pan_is_not_a_cut():
    grad = np.tile(np.linspace(0, 255, 800, dtype=np.float32), (360, 1))
    frames = np.stack([np.repeat(grad[:, i * 2:i * 2 + 640, None], 3, axis=2).astype(np.uint8) for i in range(30)])
    assert detect_shots(frames) == [(0, 30)]


def test_short_last_shot_is_merged():
    frames = np.concatenate([solid((0, 0, 255), 10), solid((255, 0, 0), 3)])
    assert detect_shots(frames) == [(0, 13)]


def test_empty():
    assert detect_shots(np.zeros((0, 36, 64, 3), np.uint8)) == []
```

- [ ] **Step 2 : Vérifier que le test échoue**

Run : `docker compose run --rm test pytest tests/pipeline/analyze/test_cuts.py -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.pipeline.analyze.cuts'`

- [ ] **Step 3 : Implémenter**

`clipfactory/pipeline/analyze/cuts.py` :

```python
"""Coupes franches : histogramme de couleurs OU saut de pixels isolé (l'histogramme seul rate les coupes
entre plans de même couleur, ex. vlog en salle de sport ; un panoramique donne des différences continues, pas un pic)."""
import cv2
import numpy as np


def detect_shots(frames: np.ndarray, hist_thresh: float = 0.55, diff_min: float = 18.0, diff_ratio: float = 3.0,
                 min_len: int = 6) -> list[tuple[int, int]]:
    n = len(frames)
    if n == 0:
        return []
    hists, small = [], []
    for f in frames:
        hsv = cv2.cvtColor(f, cv2.COLOR_BGR2HSV)
        h = cv2.calcHist([hsv], [0, 1], None, [32, 32], [0, 180, 0, 256])
        hists.append(cv2.normalize(h, h).flatten())
        gray = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        small.append(cv2.resize(gray, (64, 36), interpolation=cv2.INTER_AREA).astype(np.float32))
    diff = np.array([0.0] + [float(np.mean(np.abs(small[i] - small[i - 1]))) for i in range(1, n)])
    cuts = [0]
    for i in range(1, n):
        around = np.r_[diff[max(1, i - 6):i], diff[i + 1:i + 7]]
        neigh = float(np.median(around)) if around.size else 0.0
        is_cut = (cv2.compareHist(hists[i - 1], hists[i], cv2.HISTCMP_CORREL) < hist_thresh
                  or (diff[i] > diff_min and diff[i] > diff_ratio * neigh))
        if is_cut and i - cuts[-1] >= min_len:
            cuts.append(i)
    if len(cuts) > 1 and n - cuts[-1] < min_len:
        cuts.pop()  # dernier plan trop court : fusionné avec le précédent
    return list(zip(cuts, cuts[1:] + [n]))
```

- [ ] **Step 4 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/pipeline/analyze/test_cuts.py -q`
Expected : PASS (5 tests)

- [ ] **Step 5 : Commit**

```bash
git add clipfactory/pipeline/analyze tests/pipeline/analyze
git commit -m "feat(analyze): détection des coupes par histogramme et saut de pixels"
```

---

### Task 13 : Détection et suivi des personnes

**Files :**
- Create : `clipfactory/pipeline/analyze/tracking.py`, `clipfactory/pipeline/analyze/detect.py`, `tests/pipeline/analyze/test_tracking.py`, `tests/pipeline/analyze/test_detect_gpu.py`

**Interfaces :**
- Consumes : `FramingParams` (tâche 3), `read_frames` (tâche 6), `atomic_path` (tâche 1).
- Produces :
  - `FrameDets` (TypedDict `persons: list[list[float]]` avec des boîtes `[x0, y0, x1, y1]` normalisées, `faces: list[list[float]]` avec `[cx, cy, w]` normalisés) ;
  - `Cand(x, y, size, box, is_face)` (NamedTuple) ;
  - `Track` (dataclass `pts: dict[int, Cand]`, `last: int`, méthodes `weight()`, `face_ratio()`, `mean_x()`) ;
  - `anchors(d) -> list[Cand]` ;
  - `iou(a, b) -> float` ;
  - `track_shot(dets, a, b, max_lost=12) -> list[Track]` ;
  - `camera_path(track, a, b, fps, key=0, dead_zone=0.035, smooth_s=0.35) -> np.ndarray` ;
  - `main_people(tracks, n, p) -> list[Track]` (0, 1 ou 2 pistes) ;
  - `Detector(models_dir)` avec `.detect(frames) -> list[FrameDets]` ;
  - `ensure_model(path, url) -> Path`.

- [ ] **Step 1 : Écrire les tests qui échouent**

`tests/pipeline/analyze/test_tracking.py` :

```python
import numpy as np

from clipfactory.config import FramingParams
from clipfactory.pipeline.analyze.tracking import Cand, Track, anchors, camera_path, main_people, track_shot


def person(cx, w=0.2, top=0.1, bottom=1.0):
    return [cx - w / 2, top, cx + w / 2, bottom]


def test_anchors_face_body_and_closeup():
    d = {"persons": [person(0.3), person(0.7)], "faces": [[0.3, 0.2, 0.06], [0.5, 0.5, 0.3]]}
    got = anchors(d)
    assert got[0].is_face and (got[0].x, got[0].y) == (0.3, 0.2)
    assert not got[1].is_face and abs(got[1].y - (0.1 + 0.12 * 0.9)) < 1e-9  # tête estimée
    assert got[2].is_face and got[2].x == 0.5                              # gros plan sans corps


def test_one_person_moving_is_one_track():
    dets = [{"persons": [person(0.3 + i * 0.005)], "faces": [[0.3 + i * 0.005, 0.2, 0.06]]} for i in range(30)]
    tracks = track_shot(dets, 0, 30)
    assert len(tracks) == 1 and len(tracks[0].pts) == 30


def test_two_people_and_short_gap():
    dets = []
    for i in range(30):
        persons = [person(0.2)] + ([] if 10 <= i < 15 else [person(0.8)])
        dets.append({"persons": persons, "faces": []})
    tracks = sorted(track_shot(dets, 0, 30), key=Track.mean_x)
    assert len(tracks) == 2 and len(tracks[1].pts) == 25  # la même piste reprend après 5 images manquantes


def track_of(xs, is_face=True, size=0.06):
    return Track(pts={i: Cand(x, 0.2, size, (x - 0.1, 0.1, x + 0.1, 1.0), is_face) for i, x in xs.items()},
                 last=max(xs))


def test_camera_path_ignores_jitter():
    rng = np.random.default_rng(0)
    t = track_of({i: 0.5 + rng.uniform(-0.01, 0.01) for i in range(50)})
    path = camera_path(t, 0, 50, fps=25)
    assert np.ptp(path) < 0.02


def test_camera_path_follows_a_move_and_fills_gaps():
    t = track_of({0: 0.3, 1: 0.3, 2: 0.3, 40: 0.7, 41: 0.7, 42: 0.7, 43: 0.7, 44: 0.7, 45: 0.7, 46: 0.7, 47: 0.7,
                  48: 0.7, 49: 0.7})
    path = camera_path(t, 0, 50, fps=25)
    assert len(path) == 50 and not np.isnan(path).any()
    assert path[0] < 0.35 and path[-1] > 0.6 and np.all(np.diff(path) >= -1e-9)


def test_main_people_prefers_faces_and_drops_small_extras():
    p = FramingParams()
    sara = track_of({i: 0.3 for i in range(50)})
    togi = track_of({i: 0.7 for i in range(50)})
    stranger = track_of({i: 0.9 for i in range(50)}, is_face=False, size=0.2)
    tiny = track_of({i: 0.1 for i in range(50)}, size=0.005)
    got = main_people([stranger, sara, tiny, togi], 50, p)
    assert {id(t) for t in got} == {id(sara), id(togi)}


def test_main_people_falls_back_to_largest_body():
    body = track_of({i: 0.5 for i in range(50)}, is_face=False, size=0.3)
    assert main_people([body], 50, FramingParams()) == [body]
    assert main_people([], 50, FramingParams()) == []
```

`tests/pipeline/analyze/test_detect_gpu.py` :

```python
from pathlib import Path

import pytest

from clipfactory.media import read_frames
from clipfactory.pipeline.analyze.detect import Detector

FIXTURE = Path("/app/data/fixtures/vlog_pullup.mp4")
pytestmark = pytest.mark.gpu


@pytest.mark.skipif(not FIXTURE.exists(), reason="fixture locale absente (voir tâche 13, étape 5)")
def test_detects_two_people_in_conversation(tmp_path):
    frames = read_frames(FIXTURE, 1.0, 2.0, 640, 360)
    dets = Detector(Path("/app/data/models")).detect(frames)
    assert len(dets) == len(frames)
    assert sum(len(d["persons"]) >= 2 for d in dets) > 0.8 * len(dets)
    assert sum(len(d["faces"]) >= 1 for d in dets) > 0.8 * len(dets)
    assert all(0 <= v <= 1 for d in dets for f in d["faces"] for v in f[:2])
```

- [ ] **Step 2 : Vérifier que les tests échouent**

Run : `docker compose run --rm test pytest tests/pipeline/analyze/test_tracking.py -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.pipeline.analyze.tracking'`

- [ ] **Step 3 : Implémenter le suivi**

`clipfactory/pipeline/analyze/tracking.py` :

```python
"""Suivi des personnes dans un plan : visage si visible, sinon tête estimée d'après le corps ;
trajectoire de caméra lissée hors ligne (sans retard) avec zone morte, comme un cadreur."""
from dataclasses import dataclass, field
from typing import NamedTuple, TypedDict

import numpy as np

from clipfactory.config import FramingParams


class FrameDets(TypedDict):
    persons: list[list[float]]  # [x0, y0, x1, y1] normalisés
    faces: list[list[float]]    # [cx, cy, w] normalisés


class Cand(NamedTuple):
    x: float
    y: float
    size: float
    box: tuple[float, float, float, float]
    is_face: bool


@dataclass
class Track:
    pts: dict[int, Cand] = field(default_factory=dict)
    last: int = -1

    def weight(self) -> float:  # présence × taille : écarte les figurants
        return sum(c.size for c in self.pts.values())

    def face_ratio(self) -> float:
        return sum(c.is_face for c in self.pts.values()) / max(1, len(self.pts))

    def mean_x(self) -> float:
        return float(np.mean([c.x for c in self.pts.values()]))


def anchors(d: FrameDets) -> list[Cand]:
    cands, used = [], set()
    for x0, y0, x1, y1 in d["persons"]:
        inside = [i for i, f in enumerate(d["faces"])
                  if i not in used and x0 <= f[0] <= x1 and y0 <= f[1] <= y0 + 0.5 * (y1 - y0)]
        if inside:
            i = max(inside, key=lambda i: d["faces"][i][2])
            used.add(i)
            fx, fy, fw = d["faces"][i]
            cands.append(Cand(fx, fy, fw, (x0, y0, x1, y1), True))
        else:  # visage perdu (dos, tête levée, masque) : tête estimée à 12 % du haut du corps
            cands.append(Cand((x0 + x1) / 2, y0 + 0.12 * (y1 - y0), 0.35 * (x1 - x0), (x0, y0, x1, y1), False))
    for i, (fx, fy, fw) in enumerate(d["faces"]):  # gros plans où YOLO ne voit pas de corps
        if i not in used:
            cands.append(Cand(fx, fy, fw, (fx - fw, fy - fw, fx + fw, fy + 3 * fw), True))
    return cands


def iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter + 1e-9)


def track_shot(dets: list[FrameDets], a: int, b: int, max_lost: int = 12) -> list[Track]:
    tracks: list[Track] = []
    for i in range(a, b):
        cands = anchors(dets[i])
        live = [t for t in tracks if i - t.last <= max_lost]
        pairs = sorted(((iou(t.pts[t.last].box, c.box), ti, ci) for ti, t in enumerate(live)
                        for ci, c in enumerate(cands)), reverse=True)
        took_t, took_c = set(), set()
        for score, ti, ci in pairs:
            if score < 0.2 or ti in took_t or ci in took_c:
                continue
            live[ti].pts[i] = cands[ci]
            live[ti].last = i
            took_t.add(ti)
            took_c.add(ci)
        for ci, c in enumerate(cands):
            if ci not in took_c:
                tracks.append(Track(pts={i: c}, last=i))
    return tracks


def camera_path(track: Track, a: int, b: int, fps: float, key: int = 0, dead_zone: float = 0.035,
                smooth_s: float = 0.35) -> np.ndarray:
    """Coordonnée (0 = x, 1 = y) : trous interpolés, médiane sur 5 images, zone morte, lissage gaussien symétrique."""
    n = b - a
    raw = np.full(n, np.nan)
    for i, c in track.pts.items():
        raw[i - a] = c[key]
    known = np.flatnonzero(~np.isnan(raw))
    raw = np.interp(np.arange(n), known, raw[known])
    raw = np.array([np.median(raw[max(0, k - 2):k + 3]) for k in range(n)])
    cam = np.empty(n)
    cam[0] = raw[0]
    for k in range(1, n):  # on ne rattrape que ce qui dépasse la zone morte
        delta = raw[k] - cam[k - 1]
        cam[k] = cam[k - 1] + np.sign(delta) * max(0.0, abs(delta) - dead_zone)
    sigma = max(smooth_s * fps, 1e-6)
    kx = np.arange(-int(3 * sigma), int(3 * sigma) + 1)
    kern = np.exp(-kx ** 2 / (2 * sigma ** 2))
    kern /= kern.sum()
    return np.convolve(np.pad(cam, len(kx) // 2, mode="edge"), kern, mode="valid")[:n]


def main_people(tracks: list[Track], n: int, p: FramingParams) -> list[Track]:
    """Au plus 2 pistes à cadrer. Une « personne » a un visage vu sur >= 30 % de sa piste ; sans personne,
    la plus grande piste de corps sert de secours (mains, dos, action)."""
    present = sorted((t for t in tracks if len(t.pts) >= p.min_presence * n), key=Track.weight, reverse=True)
    people = [t for t in present if t.face_ratio() >= p.min_face_ratio]
    chosen = people or present[:1]
    if len(chosen) > 1 and chosen[1].weight() < p.secondary_ratio * chosen[0].weight():
        chosen = chosen[:1]
    return chosen[:2]
```

- [ ] **Step 4 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/pipeline/analyze/test_tracking.py -q`
Expected : PASS (7 tests)

- [ ] **Step 5 : Implémenter le détecteur et vérifier sur GPU**

Créer la fixture locale. La vidéo de Sara Saffari est encore dans `data/source.mp4` depuis le prototype :

```bash
docker compose run --rm test ffmpeg -v error -y -ss 297.72 -t 74.74 -i data/source.mp4 -c copy data/fixtures/vlog_pullup.mp4
```

`clipfactory/pipeline/analyze/detect.py` :

```python
"""Détection par image : corps (YOLO, GPU) et visages (YuNet, OpenCV), en coordonnées normalisées."""
import urllib.request
from pathlib import Path

import cv2
import numpy as np

from clipfactory.pipeline.analyze.tracking import FrameDets
from clipfactory.storage import atomic_path

YOLO_URL = "https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo11n.pt"
YUNET_URL = ("https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/"
             "face_detection_yunet_2023mar.onnx")


def ensure_model(path: Path, url: str) -> Path:
    if not path.exists():
        with atomic_path(path) as tmp, urllib.request.urlopen(url, timeout=120) as r:
            tmp.write_bytes(r.read())
    return path


class Detector:
    def __init__(self, models_dir: Path, batch: int = 32):
        from ultralytics import YOLO

        self.yolo = YOLO(str(ensure_model(models_dir / "yolo11n.pt", YOLO_URL)))
        self.yunet_path = str(ensure_model(models_dir / "yunet.onnx", YUNET_URL))
        self.face = None
        self.batch = batch

    def _faces(self, frame: np.ndarray) -> list[list[float]]:
        h, w = frame.shape[:2]
        if self.face is None:
            self.face = cv2.FaceDetectorYN.create(self.yunet_path, "", (w, h), 0.75)
        self.face.setInputSize((w, h))
        _, found = self.face.detect(frame)
        if found is None:
            return []
        return [[(x + fw / 2) / w, (y + fh / 2) / h, fw / w]
                for x, y, fw, fh, *rest in found if rest[-1] > 0.75 and fw > w * 0.04]

    def detect(self, frames: np.ndarray) -> list[FrameDets]:
        out: list[FrameDets] = []
        for k in range(0, len(frames), self.batch):
            batch = list(frames[k:k + self.batch])
            results = self.yolo.predict(batch, device=0, classes=[0], conf=0.4, imgsz=640, verbose=False)
            for f, r in zip(batch, results):
                h, w = f.shape[:2]
                persons = [[x0 / w, y0 / h, x1 / w, y1 / h] for x0, y0, x1, y1 in r.boxes.xyxy.cpu().numpy()]
                out.append(FrameDets(persons=persons, faces=self._faces(f)))
        return out
```

Run : `docker compose run --rm test-gpu pytest -m gpu tests/pipeline/analyze/test_detect_gpu.py -q`
Expected : PASS (1 test). Les modèles sont téléchargés dans `data/models/` au premier lancement.

- [ ] **Step 6 : Commit**

```bash
git add clipfactory/pipeline/analyze/tracking.py clipfactory/pipeline/analyze/detect.py tests/pipeline/analyze/test_tracking.py tests/pipeline/analyze/test_detect_gpu.py
git commit -m "feat(analyze): détection YOLO + YuNet et suivi des personnes avec trajectoire lissée"
```

---

### Task 14 : Choix du cadrage image par image

**Files :**
- Create : `clipfactory/pipeline/analyze/layout.py`, `tests/pipeline/analyze/test_layout.py`

**Interfaces :**
- Consumes : `Track`, `Cand` (tâche 13), `FramingParams` (tâche 3).
- Produces : `choose_layout(tracks: list[Track], xs: list[np.ndarray], a: int, b: int, fps: float, crop_wn: float, p: FramingParams) -> list[str]`, avec deux pistes triées de gauche à droite. Chaque image reçoit l'une des étiquettes suivantes :
  - `"S0"` : la personne de gauche seule ;
  - `"S1"` : la personne de droite seule ;
  - `"DUO"` : un cadre centré sur leur milieu ;
  - `"STACK"` : écran partagé.

- [ ] **Step 1 : Écrire le test qui échoue**

`tests/pipeline/analyze/test_layout.py` :

```python
import numpy as np

from clipfactory.config import FramingParams
from clipfactory.pipeline.analyze.layout import choose_layout
from clipfactory.pipeline.analyze.tracking import Cand, Track

P = FramingParams()
CROP_WN = 1080 * 9 / 16 / 1920  # ≈ 0.316


def track(x, frames, area=0.1):
    side = area ** 0.5
    return Track(pts={i: Cand(x, 0.2, 0.06, (x - side / 2, 0.0, x + side / 2, side), True) for i in frames}, last=max(frames))


def layout(t0, t1, n):
    xs = [np.full(n, t0.mean_x()), np.full(n, t1.mean_x())]
    return choose_layout([t0, t1], xs, 0, n, 25.0, CROP_WN, P)


def test_far_apart_comparable_is_stack():
    assert set(layout(track(0.2, range(100)), track(0.8, range(100)), 100)) == {"STACK"}


def test_close_together_is_duo():
    assert set(layout(track(0.45, range(100)), track(0.55, range(100)), 100)) == {"DUO"}


def test_lost_person_leaves_only_the_other():
    labels = layout(track(0.2, range(100)), track(0.8, range(40)), 100)
    assert labels[:30] == ["STACK"] * 30
    assert labels[-40:] == ["S0"] * 40  # la personne de droite a disparu


def test_dominant_person_is_shown_alone():
    labels = layout(track(0.2, range(100), area=0.01), track(0.8, range(100), area=0.3), 100)
    assert set(labels) == {"S1"}


def test_dominance_hysteresis_holds_between_thresholds():
    big = Track(pts={}, last=99)
    for i in range(100):  # rapport qui oscille entre 2.0 et 3.0 : on reste en dominance une fois entrés
        area = 0.3 if i < 30 else (0.2 if (i // 10) % 2 else 0.3)
        side = area ** 0.5
        big.pts[i] = Cand(0.8, 0.2, 0.06, (0.8 - side / 2, 0, 0.8 + side / 2, side), True)
    labels = layout(track(0.2, range(100), area=0.1), big, 100)
    assert set(labels) == {"S1"}


def test_short_blip_is_absorbed():
    left = track(0.2, range(100))
    right = track(0.8, [i for i in range(100) if not 50 <= i < 70])  # 20 images de trou, présence lissée ±6
    labels = layout(left, right, 100)
    runs = [labels[0]] + [labels[i] for i in range(1, 100) if labels[i] != labels[i - 1]]
    assert all(labels.count(L) >= int(P.min_run_s * 25) for L in set(labels))
    assert runs[0] == "STACK"
```

- [ ] **Step 2 : Vérifier que le test échoue**

Run : `docker compose run --rm test pytest tests/pipeline/analyze/test_layout.py -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.pipeline.analyze.layout'`

- [ ] **Step 3 : Implémenter**

`clipfactory/pipeline/analyze/layout.py` :

```python
"""Cadrage image par image pour deux personnes (spec §7), validé sur le clip des tractions :
une seule personne si l'autre est perdue ou si l'une domine l'image, écran partagé si elles sont trop éloignées."""
import numpy as np

from clipfactory.config import FramingParams
from clipfactory.pipeline.analyze.tracking import Track


def _areas(track: Track, a: int, n: int) -> np.ndarray:
    raw = np.full(n, np.nan)
    for i, c in track.pts.items():
        x0, y0, x1, y1 = c.box
        raw[i - a] = (x1 - x0) * (y1 - y0)
    known = np.flatnonzero(~np.isnan(raw))
    return np.interp(np.arange(n), known, raw[known])


def _absorb_short_runs(labels: list[str], min_run: int) -> list[str]:
    """Un cadrage plus court que `min_run` images prend le cadrage précédent (le suivant en début de plan)."""
    n = len(labels)
    while True:
        runs, start = [], 0
        for k in range(1, n + 1):
            if k == n or labels[k] != labels[start]:
                runs.append((start, k))
                start = k
        short = next((r for r, (lo, hi) in enumerate(runs) if hi - lo < min_run), None)
        if len(runs) == 1 or short is None:
            return labels
        lo, hi = runs[short]
        fill = labels[runs[short - 1][0]] if short > 0 else labels[runs[short + 1][0]]
        labels[lo:hi] = [fill] * (hi - lo)


def choose_layout(tracks: list[Track], xs: list[np.ndarray], a: int, b: int, fps: float, crop_wn: float,
                  p: FramingParams) -> list[str]:
    n = b - a
    window = np.ones(2 * p.presence_window + 1)
    present = [np.convolve([a + k in t.pts for k in range(n)], window, mode="same") > 0 for t in tracks]
    areas = [_areas(t, a, n) for t in tracks]
    log_r = np.log(np.maximum(areas[0], 1e-6) / np.maximum(areas[1], 1e-6))
    half = int(p.dominance_smooth_s / 2 * fps)
    log_r = np.array([np.median(log_r[max(0, k - half):k + half + 1]) for k in range(n)])
    size = max(float(np.median([c.size for c in t.pts.values()])) for t in tracks)
    labels: list[str] = []
    dominant: str | None = None
    for k in range(n):
        if dominant is None and abs(log_r[k]) >= np.log(p.dominance):
            dominant = "S0" if log_r[k] > 0 else "S1"
        elif dominant is not None and abs(log_r[k]) < np.log(p.dominance_exit):
            dominant = None
        p0, p1 = present[0][k], present[1][k]
        if p0 and p1:
            if dominant:
                labels.append(dominant)
            elif abs(xs[0][k] - xs[1][k]) + size > p.fit_ratio * crop_wn:
                labels.append("STACK")
            else:
                labels.append("DUO")
        elif p0 or p1:
            labels.append("S0" if p0 else "S1")
        else:
            labels.append(labels[-1] if labels else ("S0" if areas[0][0] >= areas[1][0] else "S1"))
    return _absorb_short_runs(labels, int(p.min_run_s * fps))
```

- [ ] **Step 4 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/pipeline/analyze/test_layout.py -q`
Expected : PASS (6 tests)

- [ ] **Step 5 : Commit**

```bash
git add clipfactory/pipeline/analyze/layout.py tests/pipeline/analyze/test_layout.py
git commit -m "feat(analyze): cadrage image par image (présence, dominance avec hystérésis, écran partagé)"
```

---

### Task 15 : Plan de cadrage et étape analyze

**Files :**
- Create : `clipfactory/pipeline/analyze/textzones.py`, `clipfactory/pipeline/analyze/screens.py`, `clipfactory/pipeline/analyze/plan.py`, `clipfactory/pipeline/analyze/handler.py`, `tests/pipeline/analyze/test_plan.py`

**Interfaces :**
- Consumes :
  - `detect_shots` (tâche 12) ;
  - `track_shot`, `main_people`, `camera_path`, `Detector` (tâche 13) ;
  - `choose_layout` (tâche 14) ;
  - `FramingParams`, `load_framing` (tâche 3) ;
  - `read_frames` (tâche 6), `clip_dir`, `atomic_write_text`, `Clip` ;
  - `PermanentError`.
- Produces :
  - `OcrFn = Callable[[np.ndarray], list[tuple[list, str, float]]]` ;
  - `text_runs(ocr_fn, frames, a, b, p) -> list[tuple[int, int, float]]` (début, fin, haut normalisé du texte) ;
  - `content_box(frames, a, b) -> list[float] | None` (`[x0, y0, w, h]` normalisés) ;
  - `analysis_size(w, h, longest=640) -> tuple[int, int]` ;
  - `PLAN_VERSION = "plan/v1"` ;
  - `ShotPlan(a, b, layout, x, zoom, sx, sy, size, box, fallback)` ;
  - `ClipPlan(version, start, end, fps, fps_str, src_w, src_h, frames, shots)`, avec les méthodes `.locate(i) -> tuple[ShotPlan, int]`, `.seams() -> list[tuple[float, float]]` et `.fallback_ratio() -> float` ;
  - `build_plan(frames, dets, shots, ocr_fn, p, *, src_w, src_h, fps, fps_str, start, end) -> ClipPlan` ;
  - le handler `analyze(s, task)`, qui écrit `clips/<id>/plan.json` et renseigne `clip.plan_path` et `clip.plan_version`.
- Unités de `zoom` : hauteur de recadrage en **pixels de la source**. `p.zoom_max_h` est exprimé pour une source de 1080 px de haut et ramené à la vraie hauteur.

- [ ] **Step 1 : Écrire le test qui échoue**

`tests/pipeline/analyze/test_plan.py` :

```python
import numpy as np

from clipfactory.config import FramingParams
from clipfactory.pipeline.analyze.plan import ClipPlan, analysis_size, build_plan
from clipfactory.pipeline.analyze.screens import content_box
from clipfactory.pipeline.analyze.textzones import text_runs

P = FramingParams()


def gray(n, value=90, h=360, w=640):
    return np.full((n, h, w, 3), value, np.uint8)


def no_ocr(img):
    return []


def person(cx):
    return [cx - 0.1, 0.1, cx + 0.1, 1.0]


def two_people(n):
    return [{"persons": [person(0.2), person(0.8)], "faces": [[0.2, 0.2, 0.06], [0.8, 0.2, 0.06]]}] * n


def plan_for(frames, dets, shots, ocr=no_ocr, src=(1920, 1080)):
    return build_plan(frames, dets, shots, ocr, P, src_w=src[0], src_h=src[1], fps=25.0, fps_str="25/1",
                      start=10.0, end=10.0 + len(frames) / 25)


def test_analysis_size():
    assert analysis_size(1920, 1080) == (640, 360)
    assert analysis_size(1080, 1920) == (360, 640)
    assert analysis_size(1280, 720) == (640, 360)


def test_text_runs_extend_and_merge():
    frames = gray(60)

    def ocr(img):  # texte détecté seulement sur les images 20 et 25 (échantillonnées toutes les 5)
        return [([[0, 10], [100, 10], [100, 40], [0, 40]], "gérer le contexte", 0.95)] if ocr.i in (20, 25) else []

    calls = []

    def wrapped(img):
        ocr.i = len(calls) * P.ocr_step
        calls.append(1)
        return ocr(img)

    runs = text_runs(wrapped, frames, 0, 60, P)
    assert len(runs) == 1 and runs[0][0] == 15 and runs[0][1] == 31
    assert abs(runs[0][2] - (int(360 * P.text_band) + 10) / 360) < 1e-6


def test_low_confidence_or_short_text_is_ignored():
    frames = gray(20)
    junk = [([[0, 0], [5, 0], [5, 5], [0, 5]], "福", 0.99), ([[0, 0], [5, 0], [5, 5], [0, 5]], "hello", 0.5)]
    assert text_runs(lambda img: junk, frames, 0, 20, P) == []


def test_content_box_on_screen_capture():
    frames = gray(10, value=5)
    frames[:, 120:240, 200:440] = 200  # zone utile claire au milieu d'un fond noir
    x0, y0, w, h = content_box(frames, 0, 10)
    assert 0.2 < x0 < 0.32 and 0.25 < y0 < 0.34 and 0.4 <= w < 0.5 and 0.3 < h < 0.5
    assert content_box(gray(10, value=200), 0, 10) is None  # plein cadre : rien à resserrer


def test_build_plan_layouts():
    frames = np.concatenate([gray(40), gray(40, value=5)])
    frames[40:, 120:240, 200:440] = 200
    dets = two_people(40) + [{"persons": [], "faces": []}] * 40
    plan = plan_for(frames, dets, [(0, 40), (40, 80)])
    assert set(plan.shots[0].layout) == {"STACK"} and plan.shots[0].sx is not None
    assert set(plan.shots[1].layout) == {"FIT"} and plan.shots[1].box is not None
    assert plan.seams() == [(0.0, 1.6)]


def test_empty_shot_without_screen_is_center_fallback():
    plan = plan_for(gray(30), [{"persons": [], "faces": []}] * 30, [(0, 30)])
    shot = plan.shots[0]
    assert shot.fallback and set(shot.layout) == {"S0"} and set(shot.x) == {0.5}
    assert plan.fallback_ratio() == 1.0


def test_text_zoom_on_single_person_shot():
    dets = [{"persons": [person(0.5)], "faces": [[0.5, 0.2, 0.06]]}] * 40

    def ocr(img):
        return [([[0, 20], [300, 20], [300, 60], [0, 60]], "texte incrusté", 0.95)]

    plan = plan_for(gray(40), dets, [(0, 40)], ocr=ocr)
    zoom = plan.shots[0].zoom
    top = (int(360 * P.text_band) + 20) / 360
    assert set(zoom) == {int(min(P.zoom_max_h / 1080, top - 0.05) * 1080) // 2 * 2}


def test_plan_roundtrip_and_locate():
    plan = plan_for(gray(80), two_people(80), [(0, 30), (30, 80)])
    again = ClipPlan.model_validate_json(plan.model_dump_json())
    assert again == plan and again.frames == 80
    shot, k = again.locate(35)
    assert (shot.a, k) == (30, 5)
    assert again.locate(500)[0].a == 30  # au-delà : dernière image du dernier plan
```

- [ ] **Step 2 : Vérifier que le test échoue**

Run : `docker compose run --rm test pytest tests/pipeline/analyze/test_plan.py -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.pipeline.analyze.plan'`

- [ ] **Step 3 : Implémenter**

`clipfactory/pipeline/analyze/textzones.py` :

```python
"""Textes incrustés par le monteur d'origine dans le bas de l'image : on zoomera au-dessus."""
import re
from collections.abc import Callable

import numpy as np

from clipfactory.config import FramingParams

OcrFn = Callable[[np.ndarray], list[tuple[list, str, float]]]


def text_runs(ocr_fn: OcrFn, frames: np.ndarray, a: int, b: int, p: FramingParams) -> list[tuple[int, int, float]]:
    h = frames.shape[1]
    y0 = int(h * p.text_band)
    hits = []
    for i in range(a, b, p.ocr_step):
        tops = [y0 + min(pt[1] for pt in box) for box, text, score in ocr_fn(frames[i, y0:])
                if score > 0.85 and len(re.sub(r"\W", "", text)) >= 4]
        if tops:
            hits.append((i, min(tops) / h))
    runs: list[list] = []
    for i, top in hits:  # élargit d'un pas de chaque côté, fusionne les trous courts
        lo, hi = max(a, i - p.ocr_step), min(b, i + p.ocr_step + 1)
        if runs and lo - runs[-1][1] <= 2 * p.ocr_step:
            runs[-1][1] = hi
            runs[-1][2] = min(runs[-1][2], top)
        else:
            runs.append([lo, hi, top])
    for r in runs:  # colle aux bords du plan : pas de segment dézoomé de quelques images
        if r[0] - a < 8:
            r[0] = a
        if b - r[1] < 8:
            r[1] = b
    return [(lo, hi, top) for lo, hi, top in runs]
```

`clipfactory/pipeline/analyze/screens.py` :

```python
"""Plans sans personne : si le contenu utile est entouré de noir (capture d'écran), on le resserre."""
import cv2
import numpy as np


def content_box(frames: np.ndarray, a: int, b: int) -> list[float] | None:
    h, w = frames.shape[1:3]
    brightest = np.max([cv2.cvtColor(frames[i], cv2.COLOR_BGR2GRAY) for i in range(a, b, 5)], axis=0)
    ys, xs = np.nonzero(brightest > 90)
    if len(xs) == 0:
        return None
    pad = 0.04 * w
    x0 = max(0.0, np.percentile(xs, 2) - pad) / w
    x1 = min(w, np.percentile(xs, 98) + pad) / w
    y0 = max(0.0, np.percentile(ys, 2) - pad) / h
    y1 = min(h, np.percentile(ys, 98) + pad) / h
    if (x1 - x0) * (y1 - y0) > 0.7:
        return None  # contenu plein cadre
    bw = max(x1 - x0, 0.4)  # pas plus de 2.5x d'agrandissement
    x0 = min(max((x0 + x1) / 2 - bw / 2, 0.0), 1.0 - bw)
    return [round(x0, 4), round(y0, 4), round(bw, 4), round(y1 - y0, 4)]
```

`clipfactory/pipeline/analyze/plan.py` :

```python
"""Plan de cadrage d'un clip : pour chaque image, quel cadrage et où. Ne dépend pas du style (spec §5.2)."""
import numpy as np
from pydantic import BaseModel

from clipfactory.config import FramingParams
from clipfactory.pipeline.analyze.layout import choose_layout
from clipfactory.pipeline.analyze.screens import content_box
from clipfactory.pipeline.analyze.textzones import OcrFn, text_runs
from clipfactory.pipeline.analyze.tracking import FrameDets, camera_path, main_people, track_shot

PLAN_VERSION = "plan/v1"


class ShotPlan(BaseModel):
    a: int
    b: int
    layout: list[str]                  # par image : S0, S1, DUO, STACK, FIT
    x: list[float]                     # centre horizontal du cadre unique (normalisé)
    zoom: list[int]                    # hauteur de recadrage en pixels source (cadre unique)
    sx: list[list[float]] | None = None
    sy: list[list[float]] | None = None
    size: list[float] | None = None
    box: list[float] | None = None     # zone utile d'une capture d'écran (FIT)
    fallback: bool = False             # aucune piste : cadrage centré par défaut


class ClipPlan(BaseModel):
    version: str = PLAN_VERSION
    start: float
    end: float
    fps: float
    fps_str: str
    src_w: int
    src_h: int
    frames: int
    shots: list[ShotPlan]

    def locate(self, i: int) -> tuple[ShotPlan, int]:
        for shot in self.shots:
            if i < shot.b:
                return shot, max(0, i - shot.a)
        last = self.shots[-1]
        return last, last.b - last.a - 1

    def seams(self) -> list[tuple[float, float]]:
        """Intervalles (s, relatifs au début du clip) en écran partagé : les sous-titres passent sur la jonction."""
        spans = []
        for shot in self.shots:
            k = 0
            while k < len(shot.layout):
                if shot.layout[k] != "STACK":
                    k += 1
                    continue
                j = k
                while j < len(shot.layout) and shot.layout[j] == "STACK":
                    j += 1
                spans.append((round((shot.a + k) / self.fps, 3), round((shot.a + j) / self.fps, 3)))
                k = j
        return spans

    def fallback_ratio(self) -> float:
        return sum(s.b - s.a for s in self.shots if s.fallback) / max(1, self.frames)


def analysis_size(w: int, h: int, longest: int = 640) -> tuple[int, int]:
    scale = longest / max(w, h)
    return int(round(w * scale / 2)) * 2, int(round(h * scale / 2)) * 2


def build_plan(frames: np.ndarray, dets: list[FrameDets], shots: list[tuple[int, int]], ocr_fn: OcrFn,
               p: FramingParams, *, src_w: int, src_h: int, fps: float, fps_str: str, start: float,
               end: float) -> ClipPlan:
    crop_wn = min(1.0, src_h * 9 / 16 / src_w)
    max_zoom_frac = p.zoom_max_h / 1080
    out: list[ShotPlan] = []
    for a, b in shots:
        n = b - a
        people = main_people(track_shot(dets, a, b), n, p)
        if not people:
            if box := content_box(frames, a, b):
                out.append(ShotPlan(a=a, b=b, layout=["FIT"] * n, x=[0.5] * n, zoom=[src_h] * n, box=box))
                continue
        zoom = np.full(n, src_h, dtype=int)
        for lo, hi, top in text_runs(ocr_fn, frames, a, b, p):
            zoom[lo - a:hi - a] = int(min(max_zoom_frac, top - 0.05) * src_h) // 2 * 2
        if not people:
            out.append(ShotPlan(a=a, b=b, layout=["S0"] * n, x=[0.5] * n, zoom=zoom.tolist(), fallback=True))
            continue
        people.sort(key=lambda t: t.mean_x())
        xs = [camera_path(t, a, b, fps, 0, p.dead_zone, p.smooth_s) for t in people]
        layout = choose_layout(people, xs, a, b, fps, crop_wn, p) if len(people) == 2 else ["S0"] * n
        x = [float(xs[0][k] if L == "S0" else xs[-1][k] if L == "S1" else (xs[0][k] + xs[-1][k]) / 2)
             for k, L in enumerate(layout)]
        shot = ShotPlan(a=a, b=b, layout=layout, x=x, zoom=zoom.tolist())
        if "STACK" in layout:
            shot.sx = [v.tolist() for v in xs]
            shot.sy = [camera_path(t, a, b, fps, 1, p.dead_zone, p.smooth_s).tolist() for t in people]
            shot.size = [float(np.median([c.size for c in t.pts.values()])) for t in people]
        out.append(shot)
    return ClipPlan(start=start, end=end, fps=fps, fps_str=fps_str, src_w=src_w, src_h=src_h,
                    frames=len(frames), shots=out)
```

`clipfactory/pipeline/analyze/handler.py` :

```python
"""Étape analyze : coupes, détections, suivi, cadrage et textes incrustés, sur la plage du clip uniquement."""
from functools import lru_cache
from pathlib import Path

from sqlalchemy.orm import Session

from clipfactory.config import load_framing
from clipfactory.db.models import Clip, Task
from clipfactory.errors import PermanentError
from clipfactory.media import read_frames
from clipfactory.pipeline.analyze.cuts import detect_shots
from clipfactory.pipeline.analyze.plan import PLAN_VERSION, analysis_size, build_plan
from clipfactory.pipeline.analyze.textzones import OcrFn
from clipfactory.settings import get_settings
from clipfactory.storage import atomic_write_text, clip_dir, video_dir


@lru_cache(maxsize=1)
def _detector(models_dir: Path):
    from clipfactory.pipeline.analyze.detect import Detector
    return Detector(models_dir)


@lru_cache(maxsize=1)
def _ocr() -> OcrFn:
    from rapidocr_onnxruntime import RapidOCR
    engine = RapidOCR()
    return lambda img: engine(img, use_cls=False)[0] or []


def analyze(s: Session, task: Task) -> None:
    settings = get_settings()
    p = load_framing(settings.config_dir)
    clip = s.get(Clip, task.clip_id)
    video = clip.video
    aw, ah = analysis_size(video.width, video.height, max(p.analysis_w, p.analysis_h))
    frames = read_frames(video_dir(video.id) / "source.mp4", clip.start_s, clip.end_s, aw, ah)
    if len(frames) == 0:
        raise PermanentError("aucune image dans la plage du clip")
    dets = _detector(settings.data_dir / "models").detect(frames)
    plan = build_plan(frames, dets, detect_shots(frames), _ocr(), p, src_w=video.width, src_h=video.height,
                      fps=video.fps, fps_str=video.fps_str, start=clip.start_s, end=clip.end_s)
    path = clip_dir(video.id, clip.id) / "plan.json"
    atomic_write_text(path, plan.model_dump_json())
    clip.plan_path, clip.plan_version = str(path), PLAN_VERSION
```

- [ ] **Step 4 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/pipeline/analyze -q`
Expected : PASS (tous les tests de `analyze`, soit 26 : 5 pour les coupes, 7 pour le suivi, 6 pour le cadrage, 8 pour le plan)

- [ ] **Step 5 : Commit**

```bash
git add clipfactory/pipeline/analyze tests/pipeline/analyze/test_plan.py
git commit -m "feat(analyze): plan de cadrage par image (textes incrustés, captures d'écran) et étape analyze"
```

---

### Task 16 : Sous-titres ASS selon le modèle de style

**Files :**
- Create : `clipfactory/pipeline/render/__init__.py` (vide), `clipfactory/pipeline/render/subtitles.py`, `tests/pipeline/render/__init__.py` (vide), `tests/pipeline/render/test_subtitles.py`

**Interfaces :**
- Consumes : `TemplateConfig` (tâche 3), `Word` (tâche 6).
- Produces :
  - `ass_color(hex_rgb) -> str` ;
  - `ass_time(t) -> str` ;
  - `clean_word(text, uppercase) -> str` ;
  - `group_words(words, per_group, max_chars) -> list[list[dict]]`, où chaque mot porte une clé `t` avec son texte nettoyé ;
  - `group_font_size(group, tpl) -> int` ;
  - `build_ass(words, t0, dur, title, tpl, seams, out_w=1080, out_h=1920) -> str`.

- [ ] **Step 1 : Écrire le test qui échoue**

`tests/pipeline/render/test_subtitles.py` :

```python
from clipfactory.config import TemplateConfig, TitleBar
from clipfactory.pipeline.render.subtitles import ass_color, ass_time, build_ass, clean_word, group_words

TPL = TemplateConfig()


def w(text, s, e):
    return {"w": text, "s": s, "e": e, "p": 0.9}


def test_color_and_time():
    assert ass_color("#FFD400") == "&H0000D4FF"
    assert ass_time(3725.456) == "1:02:05.46"
    assert ass_time(-1) == "0:00:00.00"


def test_clean_word_sanitizes_ass_syntax():
    assert clean_word(" «Bonjour»,", True) == "BONJOUR"
    assert clean_word(" {\\b1}hack}", True) == "(B1)HACK)"
    assert clean_word(" ...", True) == ""


def test_grouping_rules():
    words = [w(" un", 0, 0.2), w(" deux", 0.2, 0.4), w(" trois", 0.4, 0.6), w(" quatre", 0.6, 0.8),  # 3 max
             w(" fin.", 0.8, 1.0), w(" après", 1.0, 1.2),                                              # ponctuation
             w(" pause", 2.0, 2.2),                                                                     # silence > 0.35 s
             w(" anticonstitutionnellement", 2.2, 3.0), w(" long", 3.0, 3.2)]                           # trop de caractères
    groups = [[x["t"] for x in g] for g in group_words(words, 3, 18)]
    assert groups == [["UN", "DEUX", "TROIS"], ["QUATRE", "FIN"], ["APRÈS"], ["PAUSE"],
                      ["ANTICONSTITUTIONNELLEMENT"], ["LONG"]]


def dialogues(ass, style="Sub"):
    return [l for l in ass.splitlines() if l.startswith("Dialogue:") and f",{style}," in l]


def test_one_event_per_word_with_one_highlight():
    words = [w(" a", 0, 0.3), w(" b", 0.3, 0.6), w(" c", 0.6, 0.9)]
    ass = build_ass(words, 0.0, 1.0, "Titre", TPL, [])
    subs = dialogues(ass)
    assert len(subs) == 3
    assert all(l.count("\\c&H0000D4FF&") == 1 for l in subs)
    assert all("\\pos(540,1380)" in l for l in subs)
    assert len(dialogues(ass, "Title")) == 1 and "TITRE" in dialogues(ass, "Title")[0]


def test_seam_moves_subtitles_to_middle():
    words = [w(" a", 1.0, 1.3), w(" b", 5.0, 5.3)]
    subs = dialogues(build_ass(words, 0.0, 6.0, None, TPL, [(0.5, 2.0)]))
    assert "\\pos(540,960)" in subs[0] and "\\pos(540,1380)" in subs[1]


def test_long_group_shrinks_font_and_title_can_be_disabled():
    tpl = TemplateConfig(title_bar=TitleBar(enabled=False))
    ass = build_ass([w(" multi-multi-multi-millionaire", 0, 1)], 0.0, 1.0, "Titre", tpl, [])
    assert "\\fs49" in dialogues(ass)[0]  # 80 * 18 / 29
    assert dialogues(ass, "Title") == []


def test_times_are_relative_to_clip_start():
    ass = build_ass([w(" a", 100.5, 101.0)], 100.0, 2.0, None, TPL, [])
    assert dialogues(ass)[0].split(",")[1] == "0:00:00.50"
```

- [ ] **Step 2 : Vérifier que le test échoue**

Run : `docker compose run --rm test pytest tests/pipeline/render/test_subtitles.py -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.pipeline.render.subtitles'`

- [ ] **Step 3 : Implémenter**

`clipfactory/pipeline/render/subtitles.py` :

```python
"""Sous-titres ASS façon TikTok : 2-3 mots à la fois, mot prononcé surligné, bandeau titre optionnel."""
import re

from clipfactory.config import TemplateConfig
from clipfactory.pipeline.words import Word

GAP_S = 0.35


def ass_color(hex_rgb: str, alpha: int = 0) -> str:
    r, g, b = (int(hex_rgb.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    return f"&H{alpha:02X}{b:02X}{g:02X}{r:02X}"


def ass_time(t: float) -> str:
    t = max(t, 0.0)
    cs = int(round(t * 100))
    return f"{cs // 360000}:{cs // 6000 % 60:02d}:{cs // 100 % 60:02d}.{cs % 100:02d}"


def clean_word(text: str, uppercase: bool) -> str:
    t = re.sub(r"[«»\"“”,.…;:]", "", text.strip())
    t = t.replace("\\", "").replace("{", "(").replace("}", ")")  # jamais de balise ASS venant du texte
    return (t.upper() if uppercase else t).strip()


def group_words(words: list[Word], per_group: int, max_chars: int) -> list[list[dict]]:
    groups: list[list[dict]] = []
    cur: list[dict] = []
    for w in words:
        t = clean_word(w["w"], True)
        if not t:
            continue
        item = {**w, "t": t}
        if cur and (len(cur) == per_group
                    or sum(len(x["t"]) + 1 for x in cur) + len(t) > max_chars
                    or w["s"] - cur[-1]["e"] > GAP_S
                    or re.search(r"[.?!,]$", cur[-1]["w"].strip())):
            groups.append(cur)
            cur = []
        cur.append(item)
    if cur:
        groups.append(cur)
    return groups


def group_font_size(group: list[dict], tpl: TemplateConfig) -> int:
    n_chars = sum(len(x["t"]) + 1 for x in group) - 1
    return tpl.size if n_chars <= tpl.max_chars else int(tpl.size * tpl.max_chars / n_chars)


def build_ass(words: list[Word], t0: float, dur: float, title: str | None, tpl: TemplateConfig,
              seams: list[tuple[float, float]], out_w: int = 1080, out_h: int = 1920) -> str:
    groups = group_words(words, tpl.words_per_group, tpl.max_chars)
    if not tpl.uppercase:
        for g in groups:
            for x in g:
                x["t"] = clean_word(x["w"], False)
    hl = "{\\c" + ass_color(tpl.highlight) + "&\\fscx108\\fscy108}"
    events = []
    for gi, g in enumerate(groups):
        g_end = g[-1]["e"] + 0.2
        if gi + 1 < len(groups):
            g_end = min(g_end + 0.3, groups[gi + 1][0]["s"])
        size = group_font_size(g, tpl)
        fs = "" if size == tpl.size else "{\\fs%d}" % size
        for i, w in enumerate(g):
            s = w["s"] if i else g[0]["s"]
            e = g[i + 1]["s"] if i + 1 < len(g) else g_end
            y = out_h // 2 if any(a <= s - t0 < b for a, b in seams) else tpl.y
            text = fs + " ".join((hl + x["t"] + "{\\r}" + fs) if j == i else x["t"] for j, x in enumerate(g))
            events.append(f"Dialogue: 1,{ass_time(s - t0)},{ass_time(e - t0)},Sub,,0,0,0,,"
                          f"{{\\pos({out_w // 2},{y})}}{text}")
    if tpl.title_bar.enabled and title:
        title_text = clean_word(title, True) if tpl.uppercase else title
        events.append(f"Dialogue: 2,{ass_time(0)},{ass_time(dur)},Title,,0,0,0,,{title_text}")
    tb = tpl.title_bar
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {out_w}", f"PlayResY: {out_h}", "WrapStyle: 2", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
        "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding",
        f"Style: Sub,{tpl.font},{tpl.size},{ass_color(tpl.color)},{ass_color(tpl.color)},&H00000000,&H80000000,"
        f"0,0,0,0,100,100,0,0,1,{tpl.outline},{tpl.shadow},5,{tpl.margin_x},{tpl.margin_x},0,1",
        f"Style: Title,{tb.font},{tb.size},&H00000000,&H00000000,&H00FFFFFF,&H00FFFFFF,"
        f"0,0,0,0,100,100,0,0,3,16,0,8,80,80,{tb.margin_v},1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        *events, ""])
```

- [ ] **Step 4 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/pipeline/render/test_subtitles.py -q`
Expected : PASS (7 tests)

- [ ] **Step 5 : Commit**

```bash
git add clipfactory/pipeline/render tests/pipeline/render
git commit -m "feat(render): sous-titres ASS mot par mot selon le modèle de style"
```

---

### Task 17 : Composition des images et étape render

**Files :**
- Create : `clipfactory/pipeline/render/frame.py`, `clipfactory/pipeline/render/encode.py`, `clipfactory/pipeline/render/handler.py`, `tests/pipeline/render/test_frame.py`, `tests/pipeline/render/test_render.py`

**Interfaces :**
- Consumes :
  - `ShotPlan`, `ClipPlan` (tâche 15) ;
  - `build_ass` (tâche 16) ;
  - `iter_frames`, `probe` (tâche 6) ;
  - `TemplateConfig`, `load_framing` (tâche 3) ;
  - `load_transcript`, `words_between` (tâche 6) ;
  - `Clip`, `Render`, `Template` (tâche 2) ;
  - `atomic_path`, `atomic_write_text`, `clip_dir`, `video_dir`, `PermanentError`.
- Produces :
  - `Rect = tuple[int, int, int, int]` ;
  - `crop_single(frame, cx, ch, out_w=1080, out_h=1920) -> tuple[np.ndarray, list[Rect]]` ;
  - `crop_stack(frame, xs, ys, sizes, face_frac, out_w=1080, out_h=1920)` ;
  - `fit_box(frame, box, out_w=1080, out_h=1920) -> np.ndarray` ;
  - `compose(frame, shot, k, face_frac, out_w=1080, out_h=1920) -> np.ndarray` ;
  - `ENCODERS` ;
  - `render_clip(src, plan, ass_path, dst, encoder, face_frac) -> int` (nombre d'images écrites) ;
  - le handler `render(s, task)` : le modèle vient de `payload["template"]`, sinon du profil de la vidéo ; le résultat est écrit dans `clips/<id>/renders/<modèle>.mp4`, avec une ligne `render` par couple (clip, modèle).

- [ ] **Step 1 : Écrire les tests qui échouent**

`tests/pipeline/render/test_frame.py` :

```python
import numpy as np
import pytest

from clipfactory.pipeline.analyze.plan import ShotPlan
from clipfactory.pipeline.render.frame import compose, crop_single

SIZES = [(1920, 1080), (1280, 720), (3840, 2160), (1080, 1920), (1080, 1080)]


def shot(layout, n=2, h=1080):
    return ShotPlan(a=0, b=n, layout=[layout] * n, x=[0.5] * n, zoom=[h] * n,
                    sx=[[0.2] * n, [0.8] * n], sy=[[0.3] * n, [0.3] * n], size=[0.06, 0.06],
                    box=[0.2, 0.3, 0.6, 0.4])


@pytest.mark.parametrize("w,h", SIZES)
@pytest.mark.parametrize("layout", ["S0", "DUO", "STACK", "FIT"])
def test_compose_any_source_size(w, h, layout):
    frame = np.random.default_rng(0).integers(0, 255, (h, w, 3), dtype=np.uint8)
    out = compose(frame, shot(layout, h=h), 0, face_frac=0.28)
    assert out.shape == (1920, 1080, 3) and out.dtype == np.uint8


def test_zoomed_single_crop():
    frame = np.zeros((1080, 1920, 3), np.uint8)
    out = compose(frame, ShotPlan(a=0, b=1, layout=["S0"], x=[0.5], zoom=[800]), 0, face_frac=0.28)
    assert out.shape == (1920, 1080, 3)


def test_crop_single_follows_center_and_clamps():
    frame = np.zeros((1080, 1920, 3), np.uint8)
    _, [(x_left, _, w, h)] = crop_single(frame, 0.0, 1080)
    _, [(x_mid, _, _, _)] = crop_single(frame, 0.5, 1080)
    _, [(x_right, _, _, _)] = crop_single(frame, 1.0, 1080)
    assert (w, h) == (608, 1080) and x_left == 0 and x_right == 1920 - 608 and x_mid == 656
```

`tests/pipeline/render/test_render.py` :

```python
import json

import pytest

from clipfactory.db.models import Clip, Moment, Render, TaskKind, Template
from clipfactory.errors import PermanentError
from clipfactory.media import probe
from clipfactory.pipeline.analyze.plan import ClipPlan, ShotPlan
from clipfactory.pipeline.render.encode import render_clip
from clipfactory.pipeline.render.handler import render
from clipfactory.queue import enqueue
from clipfactory.storage import clip_dir, video_dir
from tests.helpers import make_test_video


def plan_for(n=75, w=640, h=360):
    half = n // 2
    return ClipPlan(start=0.0, end=n / 25, fps=25.0, fps_str="25/1", src_w=w, src_h=h, frames=n, shots=[
        ShotPlan(a=0, b=half, layout=["S0"] * half, x=[0.5] * half, zoom=[h] * half),
        ShotPlan(a=half, b=n, layout=["STACK"] * (n - half), x=[0.5] * (n - half), zoom=[h] * (n - half),
                 sx=[[0.25] * (n - half), [0.75] * (n - half)], sy=[[0.3] * (n - half)] * 2, size=[0.1, 0.1])])


def test_render_clip_produces_vertical_video(tmp_path):
    src = make_test_video(tmp_path / "src.mp4", seconds=3, size="640x360")
    ass = tmp_path / "subs.ass"
    ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n")
    dst = tmp_path / "out.mp4"
    written = render_clip(src, plan_for(), ass, dst, "x264", 0.28)
    info = probe(dst)
    assert written == 75 and (info.width, info.height, info.fps_str) == (1080, 1920, "25/1")
    assert abs(info.duration - 3.0) < 0.2


def setup_clip(session, video, data_dir):
    make_test_video(video_dir(video.id) / "source.mp4", seconds=3, size="640x360")
    words = [{"w": " salut", "s": 0.2, "e": 0.8, "p": 1}, {"w": " toi", "s": 0.9, "e": 1.4, "p": 1}]
    (video_dir(video.id) / "transcript.json").write_text(json.dumps({"words": words}))
    m = Moment(video_id=video.id, start_s=0, end_s=3, score=8, hook="", reason="", title_idea="Titre",
               flags=[], selected=True, prompt_version="select/v1")
    clip = Clip(video_id=video.id, moment=m, start_s=0.0, end_s=3.0)
    session.add(clip)
    session.flush()
    plan_path = clip_dir(video.id, clip.id) / "plan.json"
    plan_path.parent.mkdir(parents=True)
    plan_path.write_text(plan_for().model_dump_json())
    clip.plan_path = str(plan_path)
    session.flush()
    return clip


def test_render_handler_default_then_other_template(session, video, data_dir):
    clip = setup_clip(session, video, data_dir)
    render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id))
    session.add(Template(name="bold", config={"highlight": "#00FF00"}))
    session.flush()
    render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id, payload={"template": "bold", "chain": False}))
    rows = session.query(Render).order_by(Render.id).all()
    assert [r.path.split("/")[-1] for r in rows] == ["classic.mp4", "bold.mp4"]
    assert all(r.size_bytes > 0 and abs(r.duration_s - 3.0) < 0.2 for r in rows)
    assert (clip_dir(video.id, clip.id) / "subs-classic.ass").read_text().count("SALUT") >= 1


def test_render_without_source_is_permanent(session, video, data_dir):
    clip = setup_clip(session, video, data_dir)
    (video_dir(video.id) / "source.mp4").unlink()
    with pytest.raises(PermanentError, match="source"):
        render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id))
```

- [ ] **Step 2 : Vérifier que les tests échouent**

Run : `docker compose run --rm test pytest tests/pipeline/render/test_frame.py tests/pipeline/render/test_render.py -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.pipeline.render.frame'`

- [ ] **Step 3 : Implémenter**

`clipfactory/pipeline/render/frame.py` :

```python
"""Composition d'une image de sortie 1080×1920 à partir d'une image source et du plan de cadrage."""
import cv2
import numpy as np

from clipfactory.pipeline.analyze.plan import ShotPlan

Rect = tuple[int, int, int, int]


def _clamp(v: float, lo: float, hi: float) -> int:
    return int(min(max(v, lo), hi))


def crop_single(frame: np.ndarray, cx: float, ch: float, out_w: int = 1080, out_h: int = 1920
                ) -> tuple[np.ndarray, list[Rect]]:
    h, w = frame.shape[:2]
    ch = int(min(ch, h))
    cw = int(round(ch * out_w / out_h))
    if cw > w:  # source étroite ou déjà verticale : on garde toute la largeur
        cw, ch = w, int(round(w * out_h / out_w))
    x = _clamp(cx * w - cw / 2, 0, w - cw)
    out = cv2.resize(frame[:ch, x:x + cw], (out_w, out_h), interpolation=cv2.INTER_CUBIC)
    return out, [(x, 0, cw, ch)]


def crop_stack(frame: np.ndarray, xs: list[float], ys: list[float], sizes: list[float], face_frac: float,
               out_w: int = 1080, out_h: int = 1920) -> tuple[np.ndarray, list[Rect]]:
    """Écran partagé : personne de gauche en haut ; visage ≈ `face_frac` de la largeur du panneau."""
    h, w = frame.shape[:2]
    ph_out = out_h // 2
    panels, rects = [], []
    for cx, cy, fw in zip(xs, ys, sizes):
        pw = min(max(fw * w / face_frac, 0.28 * w), 0.625 * w)
        ph = pw * ph_out / out_w
        if ph > h:
            ph, pw = h, h * out_w / ph_out
        if pw > w:
            pw, ph = w, w * ph_out / out_w
        pw, ph = int(pw), int(ph)
        x = _clamp(cx * w - pw / 2, 0, w - pw)
        y = _clamp(cy * h - 0.4 * ph, 0, h - ph)  # visage dans le tiers haut du panneau
        panels.append(cv2.resize(frame[y:y + ph, x:x + pw], (out_w, ph_out), interpolation=cv2.INTER_CUBIC))
        rects.append((x, y, pw, ph))
    return np.vstack(panels), rects


def fit_box(frame: np.ndarray, box: list[float] | None, out_w: int = 1080, out_h: int = 1920) -> np.ndarray:
    """Capture d'écran : zone utile agrandie (60 % de la hauteur au plus) sur un fond flou de l'image entière."""
    h, w = frame.shape[:2]
    scale = max(out_w / w, out_h / h)
    cover = cv2.resize(frame, (int(np.ceil(w * scale)), int(np.ceil(h * scale))), interpolation=cv2.INTER_AREA)
    y0, x0 = (cover.shape[0] - out_h) // 2, (cover.shape[1] - out_w) // 2
    bg = cover[y0:y0 + out_h, x0:x0 + out_w]
    small = cv2.resize(bg, (out_w // 8, out_h // 8), interpolation=cv2.INTER_AREA)
    bg = cv2.resize(cv2.GaussianBlur(small, (0, 0), 5), (out_w, out_h), interpolation=cv2.INTER_LINEAR)
    bg = (bg * 0.85).astype(np.uint8)
    bx, by, bw, bh = box or [0.0, 0.0, 1.0, 1.0]
    crop = frame[int(by * h):int((by + bh) * h), int(bx * w):int((bx + bw) * w)]
    fs = min(out_w / crop.shape[1], out_h * 0.6 / crop.shape[0])
    fg = cv2.resize(crop, (max(1, int(crop.shape[1] * fs)), max(1, int(crop.shape[0] * fs))),
                    interpolation=cv2.INTER_CUBIC)
    top = max(0, (out_h - fg.shape[0]) // 2 - 80)
    left = (out_w - fg.shape[1]) // 2
    bg[top:top + fg.shape[0], left:left + fg.shape[1]] = fg
    return bg


def compose(frame: np.ndarray, shot: ShotPlan, k: int, face_frac: float, out_w: int = 1080,
            out_h: int = 1920) -> np.ndarray:
    layout = shot.layout[k]
    if layout == "STACK":
        return crop_stack(frame, [x[k] for x in shot.sx], [y[k] for y in shot.sy], shot.size, face_frac,
                          out_w, out_h)[0]
    if layout == "FIT":
        return fit_box(frame, shot.box, out_w, out_h)
    return crop_single(frame, shot.x[k], shot.zoom[k], out_w, out_h)[0]
```

`clipfactory/pipeline/render/encode.py` :

```python
"""Décodage de la source → composition image par image en Python → encodage ffmpeg avec sous-titres et audio."""
import subprocess
from pathlib import Path

from clipfactory.media import iter_frames
from clipfactory.pipeline.analyze.plan import ClipPlan
from clipfactory.pipeline.render.frame import compose

ENCODERS = {
    "x264": ["-c:v", "libx264", "-preset", "slow", "-crf", "18"],
    "nvenc": ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "19", "-b:v", "0"],
}


def render_clip(src: Path, plan: ClipPlan, ass_path: Path, dst: Path, encoder: str, face_frac: float,
                out_w: int = 1080, out_h: int = 1920) -> int:
    dur = plan.end - plan.start
    audio = (f"[1:a]loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=in:d=0.05,"
             f"afade=t=out:st={max(dur - 0.15, 0):.2f}:d=0.15,aresample=48000[a]")
    cmd = ["ffmpeg", "-v", "error", "-y",
           "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{out_w}x{out_h}", "-r", plan.fps_str, "-i", "-",
           "-ss", f"{plan.start:.3f}", "-to", f"{plan.end:.3f}", "-i", str(src),
           "-filter_complex", f"[0:v]ass='{ass_path}'[v];{audio}", "-map", "[v]", "-map", "[a]",
           *ENCODERS[encoder], "-pix_fmt", "yuv420p", "-r", plan.fps_str,
           "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dst)]
    enc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    written = 0
    try:
        for i, frame in enumerate(iter_frames(src, plan.start, plan.end, plan.src_w, plan.src_h)):
            shot, k = plan.locate(i)
            enc.stdin.write(compose(frame, shot, k, face_frac, out_w, out_h).tobytes())
            written += 1
    except BrokenPipeError:
        pass  # ffmpeg a échoué : l'erreur est lue ci-dessous
    _, err = enc.communicate()
    if enc.returncode != 0:
        raise RuntimeError(f"encodage ffmpeg en échec : {err.decode(errors='replace')[-2000:]}")
    return written
```

`clipfactory/pipeline/render/handler.py` :

```python
"""Étape render : un fichier par couple (clip, modèle de style). Changer de modèle ne relance que cette étape."""
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.config import TemplateConfig, load_framing
from clipfactory.db.models import Clip, Render, Task, Template
from clipfactory.errors import PermanentError
from clipfactory.media import probe
from clipfactory.pipeline.analyze.plan import ClipPlan
from clipfactory.pipeline.render.encode import render_clip
from clipfactory.pipeline.render.subtitles import build_ass
from clipfactory.pipeline.words import load_transcript, words_between
from clipfactory.settings import get_settings
from clipfactory.storage import atomic_path, atomic_write_text, clip_dir, video_dir


def render(s: Session, task: Task) -> None:
    settings = get_settings()
    clip = s.get(Clip, task.clip_id)
    video = clip.video
    src = video_dir(video.id) / "source.mp4"
    if not src.exists():
        raise PermanentError("vidéo source supprimée (rétention) : impossible de refaire le rendu")
    name = task.payload.get("template") or video.profile.template.name
    tpl_row = s.scalar(select(Template).where(Template.name == name))
    if tpl_row is None:
        raise PermanentError(f"modèle de style inconnu : {name}")
    plan = ClipPlan.model_validate_json(Path(clip.plan_path).read_text(encoding="utf-8"))
    words = words_between(load_transcript(video_dir(video.id) / "transcript.json")["words"], plan.start, plan.end)
    cdir = clip_dir(video.id, clip.id)
    ass_path = cdir / f"subs-{name}.ass"
    atomic_write_text(ass_path, build_ass(words, plan.start, plan.end - plan.start, clip.moment.title_idea,
                                          TemplateConfig(**tpl_row.config), plan.seams()))
    dst = cdir / "renders" / f"{name}.mp4"
    with atomic_path(dst) as tmp:
        render_clip(src, plan, ass_path, tmp, settings.encoder, load_framing(settings.config_dir).stack_face_frac)
    row = s.scalar(select(Render).where(Render.clip_id == clip.id, Render.template_id == tpl_row.id))
    row = row or Render(clip_id=clip.id, template_id=tpl_row.id)
    row.path, row.duration_s, row.size_bytes = str(dst), probe(dst).duration, dst.stat().st_size
    s.add(row)
    s.flush()
```

- [ ] **Step 4 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/pipeline/render -q`
Expected : PASS (7 tests pour les sous-titres + 22 pour la composition + 3 pour le rendu)

- [ ] **Step 5 : Vérifier NVENC dans l'image GPU**

Run : `docker compose run --rm test-gpu sh -c "ffmpeg -hide_banner -encoders | grep h264_nvenc"`
Expected : une ligne `h264_nvenc`. Si elle est absente, l'option `CF_ENCODER=nvenc` n'est pas disponible avec le ffmpeg d'Ubuntu : laisser `x264` par défaut et le signaler dans le README (tâche 22).

- [ ] **Step 6 : Commit**

```bash
git add clipfactory/pipeline/render tests/pipeline/render
git commit -m "feat(render): composition 1080x1920 par image et encodage avec sous-titres"
```

---

### Task 18 : Contrôle automatique des clips

**Files :**
- Create : `clipfactory/pipeline/qa.py`, `tests/pipeline/test_qa.py`

**Interfaces :**
- Consumes :
  - `whisper_model` (tâche 6), `read_audio`, `probe` (tâche 6) ;
  - `group_words`, `group_font_size` (tâche 16) ;
  - `ClipPlan` (tâche 15), `TemplateConfig` (tâche 3) ;
  - `Clip`, `ClipState`, `Render`, `Template` (tâche 2) ;
  - `load_transcript`, `words_between`, `clip_dir`, `video_dir`, `PermanentError`.
- Produces :
  - `norm(word) -> str` ;
  - `boundary_ok(expected, heard) -> bool` ;
  - `font_file(name) -> str` ;
  - `overflowing_groups(words, tpl, out_w=1080) -> list[str]` ;
  - `loudness(path) -> float` ;
  - `contact_sheet(video_path, dst, every_s=1.5, cols=10) -> None` ;
  - `evaluate(first_ok, last_ok, fallback_ratio, overflows, lufs, fmt_ok) -> tuple[float, dict]` ;
  - le handler `qa(s, task, hear=None)`, où `hear(audio, language) -> list[str]` est la retranscription (Whisper par défaut). Il remplit `clip.qa_score` et `clip.qa_report`, écrit `qa.png`, puis passe le clip en `to_review` ou `auto_rejected`.
- Contrôles bloquants (spec §5.2) :
  - coupe au début (`cut_start`) ou à la fin (`cut_end`) ;
  - plus de 20 % d'images sans personne ni capture d'écran (`empty_frames`) ;
  - sous-titre qui déborde (`subtitle_overflow`) ;
  - format de sortie incorrect (`format`).

  Le volume hors de [−16, −12] LUFS (`loudness`) pénalise le score sans bloquer.

- [ ] **Step 1 : Écrire le test qui échoue**

`tests/pipeline/test_qa.py` :

```python
import json

from PIL import Image

from clipfactory.config import TemplateConfig
from clipfactory.db.models import Clip, ClipState, Moment, Render, TaskKind, Template
from clipfactory.pipeline.analyze.plan import ClipPlan, ShotPlan
from clipfactory.pipeline.qa import boundary_ok, contact_sheet, evaluate, loudness, norm, overflowing_groups, qa
from clipfactory.queue import enqueue
from clipfactory.storage import clip_dir, video_dir
from tests.helpers import make_test_video


def test_norm_and_boundary():
    assert norm(" Monstrueux.") == "monstrueux" and norm("Été!") == "ete"
    assert boundary_ok(" Claude", ["claude", "est", "un"])
    assert not boundary_ok(" monstrueux.", ["un", "temps", "monstre"])


def test_evaluate_scores_and_blocking():
    score, report = evaluate(True, True, 0.0, [], -14.0, True)
    assert score == 10 and report["blocking"] == []
    score, report = evaluate(True, False, 0.5, ["TROP LONG"], -20.0, True)
    assert score == 0 and report["blocking"] == ["cut_end", "empty_frames", "subtitle_overflow"]
    assert report["checks"]["loudness"] is False


def test_overflow_detection():
    tpl = TemplateConfig()
    ok = [{"w": " salut", "s": 0, "e": 0.5, "p": 1}, {"w": " toi", "s": 0.5, "e": 1, "p": 1}]
    assert overflowing_groups(ok, tpl) == []
    huge = TemplateConfig(size=200, max_chars=60)
    wide = [{"w": " anticonstitutionnellement", "s": 0, "e": 1, "p": 1}]
    assert overflowing_groups(wide, huge) == ["ANTICONSTITUTIONNELLEMENT"]


def test_loudness_and_contact_sheet(tmp_path):
    v = make_test_video(tmp_path / "v.mp4", seconds=6, size="1080x1920")
    assert -40 < loudness(v) < 0
    contact_sheet(v, tmp_path / "qa.png")
    img = Image.open(tmp_path / "qa.png")
    assert img.width == 10 * 216 and img.height >= 384


def test_qa_handler_with_fake_hearing(session, video, data_dir):
    make_test_video(video_dir(video.id) / "source.mp4", seconds=3, size="640x360")
    video.language, video.fps_str = "fr", "25/1"
    words = [{"w": " salut", "s": 0.2, "e": 0.8, "p": 1}, {"w": " toi", "s": 2.0, "e": 2.6, "p": 1}]
    (video_dir(video.id) / "transcript.json").write_text(json.dumps({"words": words}))
    m = Moment(video_id=video.id, start_s=0, end_s=3, score=8, hook="", reason="", title_idea="T", flags=[],
               selected=True, prompt_version="select/v1")
    clip = Clip(video_id=video.id, moment=m, start_s=0.0, end_s=3.0)
    session.add(clip)
    session.flush()
    cdir = clip_dir(video.id, clip.id)
    plan = ClipPlan(start=0, end=3, fps=25, fps_str="25/1", src_w=640, src_h=360, frames=75,
                    shots=[ShotPlan(a=0, b=75, layout=["S0"] * 75, x=[0.5] * 75, zoom=[360] * 75)])
    (cdir / "renders").mkdir(parents=True)
    (cdir / "plan.json").write_text(plan.model_dump_json())
    clip.plan_path = str(cdir / "plan.json")
    out = make_test_video(cdir / "renders" / "classic.mp4", seconds=3, size="1080x1920")
    tpl = session.query(Template).filter_by(name="classic").one()
    session.add(Render(clip_id=clip.id, template_id=tpl.id, path=str(out), duration_s=3.0, size_bytes=1))
    session.flush()
    heard = iter([["salut", "toi"], ["salut", "toi"]])
    qa(session, enqueue(session, TaskKind.QA, clip_id=clip.id), hear=lambda audio, lang: next(heard))
    assert clip.state == ClipState.TO_REVIEW and clip.qa_report["blocking"] == []
    assert (cdir / "qa.png").exists() and clip.qa_score >= 9
```

- [ ] **Step 2 : Vérifier que le test échoue**

Run : `docker compose run --rm test pytest tests/pipeline/test_qa.py -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.pipeline.qa'`

- [ ] **Step 3 : Implémenter**

`clipfactory/pipeline/qa.py` :

```python
"""Étape qa : retranscription des bornes, images vides, débordement des sous-titres, volume, format ; planche d'images."""
import math
import re
import subprocess
import unicodedata
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import ImageFont
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.config import TemplateConfig
from clipfactory.db.models import Clip, ClipState, Render, Task, Template
from clipfactory.errors import PermanentError
from clipfactory.media import probe, read_audio
from clipfactory.pipeline.analyze.plan import ClipPlan
from clipfactory.pipeline.render.subtitles import group_font_size, group_words
from clipfactory.pipeline.words import load_transcript, words_between
from clipfactory.settings import get_settings
from clipfactory.storage import clip_dir, video_dir

Hear = Callable[[np.ndarray, str | None], list[str]]
PENALTIES = {"cut_start": 4, "cut_end": 4, "empty_frames": 3, "subtitle_overflow": 2, "loudness": 1, "format": 5}
BLOCKING = ("cut_end", "cut_start", "empty_frames", "format", "subtitle_overflow")
MAX_EMPTY = 0.2
EDGE_S = 3.0


def norm(word: str) -> str:
    decomposed = unicodedata.normalize("NFKD", word.lower())
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in decomposed if not unicodedata.combining(c)))


def boundary_ok(expected: str, heard: list[str]) -> bool:
    return norm(expected) in {norm(h) for h in heard}


@lru_cache(maxsize=8)
def font_file(name: str) -> str:
    return subprocess.run(["fc-match", "-f", "%{file}", name], capture_output=True, text=True, check=True).stdout


def overflowing_groups(words, tpl: TemplateConfig, out_w: int = 1080) -> list[str]:
    limit = out_w - 2 * tpl.margin_x
    out = []
    for g in group_words(words, tpl.words_per_group, tpl.max_chars):
        text = " ".join(x["t"] for x in g)
        font = ImageFont.truetype(font_file(tpl.font), group_font_size(g, tpl))
        if font.getlength(text) * 1.08 + 2 * tpl.outline > limit:  # 1.08 : mot surligné agrandi
            out.append(text)
    return out


def loudness(path: Path) -> float:
    err = subprocess.run(["ffmpeg", "-nostats", "-i", str(path), "-af", "ebur128", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    values = re.findall(r"I:\s+(-?[\d.]+) LUFS", err)
    return float(values[-1]) if values else -70.0


def contact_sheet(video_path: Path, dst: Path, every_s: float = 1.5, cols: int = 10) -> None:
    rows = max(1, math.ceil(probe(video_path).duration / every_s / cols))
    vf = (f"fps=1/{every_s},scale=216:-1,drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
          f"text='%{{pts\\:hms}}':x=4:y=4:fontsize=14:fontcolor=yellow:box=1:boxcolor=black,tile={cols}x{rows}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(video_path), "-vf", vf, "-frames:v", "1", str(dst)],
                   check=True)


def evaluate(first_ok: bool, last_ok: bool, fallback_ratio: float, overflows: list[str], lufs: float,
             fmt_ok: bool) -> tuple[float, dict]:
    checks = {"cut_start": first_ok, "cut_end": last_ok, "empty_frames": fallback_ratio <= MAX_EMPTY,
              "subtitle_overflow": not overflows, "loudness": -16.0 <= lufs <= -12.0, "format": fmt_ok}
    score = max(0, 10 - sum(PENALTIES[k] for k, ok in checks.items() if not ok))
    report = {"checks": checks, "blocking": [k for k in BLOCKING if not checks[k]],
              "details": {"fallback_ratio": round(fallback_ratio, 3), "overflows": overflows, "lufs": lufs}}
    return score, report


def _whisper_hear(audio: np.ndarray, language: str | None) -> list[str]:
    from clipfactory.pipeline.transcribe import whisper_model
    segments, _ = whisper_model(get_settings().whisper_model).transcribe(audio, language=language,
                                                                        word_timestamps=True)
    return [w.word for seg in segments for w in seg.words or []]


def qa(s: Session, task: Task, hear: Hear | None = None) -> None:
    hear = hear or _whisper_hear
    clip = s.get(Clip, task.clip_id)
    video = clip.video
    tpl_row = video.profile.template
    render_row = s.scalar(select(Render).where(Render.clip_id == clip.id, Render.template_id == tpl_row.id))
    if render_row is None:
        raise PermanentError("aucun rendu du modèle du profil à contrôler")
    out = Path(render_row.path)
    info = probe(out)
    expected = words_between(load_transcript(video_dir(video.id) / "transcript.json")["words"],
                             clip.start_s, clip.end_s)
    heard_start = hear(read_audio(out, 0, EDGE_S), video.language)[:3]
    heard_end = hear(read_audio(out, max(0.0, info.duration - EDGE_S), None), video.language)[-3:]
    first_ok = bool(expected) and boundary_ok(expected[0]["w"], heard_start)
    last_ok = bool(expected) and boundary_ok(expected[-1]["w"], heard_end)
    plan = ClipPlan.model_validate_json(Path(clip.plan_path).read_text(encoding="utf-8"))
    fmt_ok = (info.width, info.height) == (1080, 1920) and info.fps_str == video.fps_str
    score, report = evaluate(first_ok, last_ok, plan.fallback_ratio(),
                             overflowing_groups(expected, TemplateConfig(**tpl_row.config)), loudness(out), fmt_ok)
    report["details"]["heard_start"], report["details"]["heard_end"] = heard_start, heard_end
    contact_sheet(out, clip_dir(video.id, clip.id) / "qa.png")
    clip.qa_score, clip.qa_report = score, report
    clip.state = ClipState.AUTO_REJECTED if report["blocking"] else ClipState.TO_REVIEW
```

- [ ] **Step 4 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/pipeline/test_qa.py -q`
Expected : PASS (5 tests)

- [ ] **Step 5 : Commit**

```bash
git add clipfactory/pipeline/qa.py tests/pipeline/test_qa.py
git commit -m "feat(qa): contrôle automatique des clips et planche d'images"
```

---

### Task 19 : Rétention des vidéos sources

**Files :**
- Create : `clipfactory/pipeline/cleanup.py`, `tests/pipeline/test_cleanup.py`
- Modify : `clipfactory/workers/run.py` (fonction `main`)

**Interfaces :**
- Consumes : `enqueue`, `utcnow` (tâche 4), `Task`, `Video`, `Clip`, `OPEN_TASK_STATES` (tâche 2), `video_dir`, `get_settings()`.
- Produces :
  - `has_open_tasks(s, video_id) -> bool` ;
  - le handler `cleanup(s, task)` : supprime les `source.mp4` des vidéos plus vieilles que `retention_days` et sans tâche ouverte, et renseigne `payload["deleted"]` ;
  - `ensure_daily_cleanup(s, now=None) -> bool` ;
  - `periodic(sf, interval_s=3600) -> None`.

- [ ] **Step 1 : Écrire le test qui échoue**

`tests/pipeline/test_cleanup.py` :

```python
from datetime import timedelta

from clipfactory.db.models import Task, TaskKind, Video
from clipfactory.pipeline.cleanup import cleanup, ensure_daily_cleanup
from clipfactory.queue import enqueue, utcnow
from clipfactory.storage import video_dir


def make(session, profile, age_days):
    v = Video(profile_id=profile.id, created_at=utcnow() - timedelta(days=age_days))
    session.add(v)
    session.flush()
    d = video_dir(v.id)
    (d / "renders").mkdir(parents=True)
    (d / "source.mp4").write_bytes(b"x")
    (d / "renders" / "keep.mp4").write_bytes(b"y")
    return v


def test_cleanup_deletes_only_old_idle_sources(session, profile, data_dir):
    old, recent, busy = make(session, profile, 40), make(session, profile, 2), make(session, profile, 40)
    enqueue(session, TaskKind.RENDER, video_id=busy.id)
    task = enqueue(session, TaskKind.CLEANUP)
    cleanup(session, task)
    assert not (video_dir(old.id) / "source.mp4").exists()
    assert (video_dir(old.id) / "renders" / "keep.mp4").exists()
    assert (video_dir(recent.id) / "source.mp4").exists() and (video_dir(busy.id) / "source.mp4").exists()
    assert task.payload["deleted"] == 1


def test_daily_cleanup_is_scheduled_once_per_day(session):
    now = utcnow()
    assert ensure_daily_cleanup(session, now) is True
    assert ensure_daily_cleanup(session, now + timedelta(hours=5)) is False
    assert session.query(Task).filter_by(kind="cleanup").count() == 1
```

- [ ] **Step 2 : Vérifier que le test échoue**

Run : `docker compose run --rm test pytest tests/pipeline/test_cleanup.py -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.pipeline.cleanup'`

- [ ] **Step 3 : Implémenter**

`clipfactory/pipeline/cleanup.py` :

```python
"""Rétention : les vidéos sources (lourdes) sont supprimées après `retention_days` ; plans et rendus sont gardés."""
import logging
import time
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from clipfactory.db.models import OPEN_TASK_STATES, Clip, Task, TaskKind, Video
from clipfactory.queue import enqueue, utcnow
from clipfactory.settings import get_settings
from clipfactory.storage import video_dir

log = logging.getLogger("clipfactory.cleanup")


def has_open_tasks(s: Session, video_id: int) -> bool:
    clip_ids = select(Clip.id).where(Clip.video_id == video_id)
    return bool(s.scalar(select(func.count()).select_from(Task).where(
        Task.state.in_(OPEN_TASK_STATES), or_(Task.video_id == video_id, Task.clip_id.in_(clip_ids)))))


def cleanup(s: Session, task: Task) -> None:
    cutoff = utcnow() - timedelta(days=get_settings().retention_days)
    deleted = 0
    for video in s.scalars(select(Video).where(Video.created_at < cutoff)):
        source = video_dir(video.id) / "source.mp4"
        if source.exists() and not has_open_tasks(s, video.id):
            source.unlink()
            deleted += 1
    task.payload = {**task.payload, "deleted": deleted}


def ensure_daily_cleanup(s: Session, now: datetime | None = None) -> bool:
    now = now or utcnow()
    last = s.scalar(select(func.max(Task.created_at)).where(Task.kind == TaskKind.CLEANUP))
    if last is not None and now - last < timedelta(hours=24):
        return False
    task = enqueue(s, TaskKind.CLEANUP)
    task.created_at = now
    return True


def periodic(sf: sessionmaker[Session], interval_s: float = 3600) -> None:
    while True:
        try:
            with sf() as s:
                if ensure_daily_cleanup(s):
                    s.commit()
        except Exception:
            log.exception("planification du nettoyage")
        time.sleep(interval_s)
```

Dans `clipfactory/workers/run.py`, remplacer la fin de `main` :

```python
    with ThreadPoolExecutor(settings.io_concurrency) as pool:
        for _ in range(settings.io_concurrency):
            pool.submit(_loop, sf, kinds, handlers, settings.lease_seconds, settings.poll_interval_s)
```

par :

```python
    from clipfactory.pipeline.cleanup import periodic

    with ThreadPoolExecutor(settings.io_concurrency + 1) as pool:
        pool.submit(periodic, sf)
        for _ in range(settings.io_concurrency):
            pool.submit(_loop, sf, kinds, handlers, settings.lease_seconds, settings.poll_interval_s)
```

- [ ] **Step 4 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/pipeline/test_cleanup.py tests/test_worker.py -q`
Expected : PASS (9 tests)

- [ ] **Step 5 : Commit**

```bash
git add clipfactory/pipeline/cleanup.py clipfactory/workers/run.py tests/pipeline/test_cleanup.py
git commit -m "feat(cleanup): suppression quotidienne des vidéos sources au-delà de la rétention"
```

---

### Task 20 : API

**Files :**
- Create : `clipfactory/api/__init__.py` (vide), `clipfactory/api/schemas.py`, `clipfactory/api/app.py`, `tests/api/__init__.py` (vide), `tests/api/test_api.py`

**Interfaces :**
- Consumes : `session_factory` (tâche 2), `enqueue` (tâche 4), les modèles, `get_settings()`.
- Produces :
  - `app` (FastAPI) ;
  - `get_session()` (dépendance, remplaçable dans les tests) ;
  - `normalize_url(url) -> str` ;
  - les routes : `POST /videos`, `GET /videos`, `GET /videos/{id}`, `GET /clips?state=`, `GET /clips/{id}`, `PATCH /clips/{id}`, `GET /clips/{id}/render?template=`, `GET /clips/{id}/qa.png`, `POST /clips/{id}/rerender`, `POST /clips/{id}/regen-meta`, `GET /tasks?state=`, `POST /tasks/{id}/retry`.

La spec liste les commandes `rerender`, `regen-meta` et `retry` dans la ligne de commande, qui passe par l'API. Les trois routes `POST` correspondantes et `GET /videos` en découlent.

- [ ] **Step 1 : Écrire le test qui échoue**

`tests/api/test_api.py` :

```python
import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session, normalize_url
from clipfactory.db.models import Clip, ClipMetadata, Moment, Render, Task, TaskState, Template
from clipfactory.storage import clip_dir
from tests.helpers import make_test_video


@pytest.fixture
def client(sf, profile, data_dir):
    def override():
        with sf() as s:
            yield s

    app.dependency_overrides[get_session] = override
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.mark.parametrize("url", ["https://youtu.be/abc?t=5", "https://m.youtube.com/watch?v=abc&feature=share",
                                 "https://www.youtube.com/shorts/abc", "https://youtube.com/watch?v=abc"])
def test_normalize_youtube(url):
    assert normalize_url(url) == "https://www.youtube.com/watch?v=abc"


def test_normalize_other_strips_tracking():
    assert normalize_url("https://Example.com/v?id=1&utm_source=x#frag") == "https://example.com/v?id=1"


def test_submit_url_enqueues_ingest(client, sf):
    r = client.post("/videos", json={"url": "https://youtu.be/abc", "profile": "default"})
    assert r.status_code == 201 and r.json()["existing"] is False
    with sf() as s:
        assert [t.kind for t in s.query(Task)] == ["ingest"]


def test_submit_same_url_returns_existing(client):
    first = client.post("/videos", json={"url": "https://www.youtube.com/watch?v=abc&t=10", "profile": "default"})
    again = client.post("/videos", json={"url": "https://youtu.be/abc", "profile": "default"})
    assert again.status_code == 200 and again.json()["existing"] is True
    assert again.json()["id"] == first.json()["id"]


def test_submit_errors(client, data_dir):
    assert client.post("/videos", json={"url": "https://x.y/z", "profile": "nope"}).status_code == 404
    assert client.post("/videos", json={"path": "absent.mp4", "profile": "default"}).status_code == 400
    assert client.post("/videos", json={"profile": "default"}).status_code == 422
    make_test_video(data_dir / "inbox" / "ok.mp4")
    assert client.post("/videos", json={"path": "ok.mp4", "profile": "default"}).status_code == 201


def seed_clip(sf, data_dir):
    from clipfactory.db.models import Video

    with sf() as s:
        v = Video(url="https://www.youtube.com/watch?v=zz", profile_id=1)
        s.add(v)
        s.flush()
        m = Moment(video_id=v.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="t", flags=[],
                   selected=True, prompt_version="select/v1")
        clip = Clip(video_id=v.id, moment=m, start_s=0, end_s=30, state="to_review")
        s.add(clip)
        s.flush()
        s.add(ClipMetadata(clip_id=clip.id, platform="youtube", title="a", description="b", hashtags=["#x"]))
        s.commit()
        return v.id, clip.id


def test_clip_listing_detail_and_patch(client, sf, data_dir):
    vid, cid = seed_clip(sf, data_dir)
    assert [c["id"] for c in client.get("/clips", params={"state": "to_review"}).json()] == [cid]
    detail = client.get(f"/clips/{cid}").json()
    assert detail["metadata"]["youtube"]["title"] == "a"
    r = client.patch(f"/clips/{cid}", json={"state": "approved", "metadata": {"youtube": {"title": "nouveau"}}})
    assert r.status_code == 200
    with sf() as s:
        row = s.query(ClipMetadata).filter_by(clip_id=cid, platform="youtube").one()
        assert row.title == "nouveau" and row.edited and s.get(Clip, cid).state == "approved"
    assert client.get(f"/videos/{vid}").json()["clips"][0]["state"] == "approved"


def test_rerender_regen_and_retry(client, sf, data_dir):
    vid, cid = seed_clip(sf, data_dir)
    assert client.post(f"/clips/{cid}/rerender", json={"template": "absent"}).status_code == 404
    assert client.post(f"/clips/{cid}/rerender", json={"template": "classic"}).status_code == 202
    assert client.post(f"/clips/{cid}/regen-meta").status_code == 202
    with sf() as s:
        tasks = {t.kind: t for t in s.query(Task)}
        assert tasks["render"].payload == {"template": "classic", "chain": False}
        assert tasks["metadata"].payload == {"clip_ids": [cid]}
        tasks["render"].state, tasks["render"].attempts, tasks["render"].error = TaskState.FAILED, 3, "x"
        s.commit()
        rid = tasks["render"].id
    assert client.post(f"/tasks/{rid}/retry").status_code == 200
    assert client.post(f"/tasks/{rid}/retry").status_code == 409  # déjà en attente
    assert [t["state"] for t in client.get("/tasks", params={"state": "pending"}).json()] == ["pending", "pending"]


def test_render_file(client, sf, data_dir):
    vid, cid = seed_clip(sf, data_dir)
    assert client.get(f"/clips/{cid}/render").status_code == 404
    path = make_test_video(clip_dir(vid, cid) / "renders" / "classic.mp4")
    with sf() as s:
        tpl = s.query(Template).filter_by(name="classic").one()
        s.add(Render(clip_id=cid, template_id=tpl.id, path=str(path), duration_s=2, size_bytes=path.stat().st_size))
        s.commit()
    r = client.get(f"/clips/{cid}/render")
    assert r.status_code == 200 and r.headers["content-type"] == "video/mp4"
```

- [ ] **Step 2 : Vérifier que le test échoue**

Run : `docker compose run --rm test pytest tests/api -q`
Expected : FAIL avec `ModuleNotFoundError: No module named 'clipfactory.api'`

- [ ] **Step 3 : Implémenter**

`clipfactory/api/schemas.py` :

```python
from typing import Literal

from pydantic import BaseModel, model_validator


class VideoIn(BaseModel):
    url: str | None = None
    path: str | None = None   # nom d'un fichier de data/inbox
    profile: str = "default"

    @model_validator(mode="after")
    def one_source(self) -> "VideoIn":
        if (self.url is None) == (self.path is None):
            raise ValueError("donner soit `url`, soit `path`")
        return self


class VideoOut(BaseModel):
    id: int
    state: str
    url: str | None
    title: str | None
    existing: bool = False


class ClipSummary(BaseModel):
    id: int
    video_id: int
    state: str
    start_s: float
    end_s: float
    qa_score: float | None
    title_idea: str


class TaskOut(BaseModel):
    id: int
    kind: str
    state: str
    video_id: int | None
    clip_id: int | None
    attempts: int
    duration_ms: int | None
    error: str | None
    payload: dict


class VideoDetail(VideoOut):
    language: str | None
    duration_s: float | None
    error: str | None
    clips: list[ClipSummary]
    tasks: list[TaskOut]


class PlatformText(BaseModel):
    title: str | None = None
    description: str | None = None
    hashtags: list[str] | None = None


class ClipDetail(ClipSummary):
    hook: str
    qa_report: dict | None
    metadata: dict[str, dict]
    renders: list[str]


class ClipPatch(BaseModel):
    state: Literal["approved", "rejected", "to_review"] | None = None
    metadata: dict[Literal["tiktok", "youtube", "instagram"], PlatformText] | None = None


class RerenderIn(BaseModel):
    template: str
```

`clipfactory/api/app.py` :

```python
"""API de l'usine : soumettre des vidéos, suivre le traitement, consulter et modifier les clips."""
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.api.schemas import (
    ClipDetail, ClipPatch, ClipSummary, RerenderIn, TaskOut, VideoDetail, VideoIn, VideoOut,
)
from clipfactory.db.models import (
    Clip, ClipMetadata, Profile, Render, Task, TaskKind, TaskState, Template, Video, VideoState,
)
from clipfactory.queue import enqueue
from clipfactory.settings import get_settings
from clipfactory.storage import clip_dir

app = FastAPI(title="Usine à clips")


def get_session() -> Iterator[Session]:
    from clipfactory.db.session import session_factory
    with session_factory()() as s:
        yield s


SessionDep = Annotated[Session, Depends(get_session)]


def normalize_url(url: str) -> str:
    """Une même vidéo YouTube a une seule forme ; ailleurs, on retire fragments et paramètres de suivi."""
    u = urlsplit(url.strip())
    host = u.netloc.lower().removeprefix("www.").removeprefix("m.")
    vid = None
    if host == "youtu.be":
        vid = u.path.lstrip("/").split("/")[0]
    elif host.endswith("youtube.com"):
        if u.path == "/watch":
            vid = parse_qs(u.query).get("v", [None])[0]
        elif u.path.startswith(("/shorts/", "/live/", "/embed/")):
            vid = u.path.split("/")[2]
    if vid:
        return f"https://www.youtube.com/watch?v={vid}"
    query = urlencode([(k, v) for k, v in parse_qsl(u.query) if not k.startswith("utm_")])
    return urlunsplit(((u.scheme or "https").lower(), u.netloc.lower(), u.path, query, ""))


def _video_out(v: Video, existing: bool = False) -> VideoOut:
    return VideoOut(id=v.id, state=v.state, url=v.url, title=v.title, existing=existing)


def _clip_summary(c: Clip) -> ClipSummary:
    return ClipSummary(id=c.id, video_id=c.video_id, state=c.state, start_s=c.start_s, end_s=c.end_s,
                       qa_score=c.qa_score, title_idea=c.moment.title_idea)


def _task_out(t: Task) -> TaskOut:
    return TaskOut(id=t.id, kind=t.kind, state=t.state, video_id=t.video_id, clip_id=t.clip_id,
                   attempts=t.attempts, duration_ms=t.duration_ms, error=t.error, payload=t.payload)


def _get(s: Session, model, id_: int):
    row = s.get(model, id_)
    if row is None:
        raise HTTPException(404, f"{model.__tablename__} {id_} introuvable")
    return row


@app.post("/videos", response_model=VideoOut, status_code=201)
def submit_video(body: VideoIn, s: SessionDep, response: Response) -> VideoOut:
    profile = s.scalar(select(Profile).where(Profile.name == body.profile))
    if profile is None:
        raise HTTPException(404, f"profil inconnu : {body.profile}")
    if body.url:
        url = normalize_url(body.url)
        existing = s.scalar(select(Video).where(Video.url == url, Video.state != VideoState.FAILED))
        if existing is not None:
            response.status_code = 200
            return _video_out(existing, existing=True)
        video = Video(url=url, profile_id=profile.id)
    else:
        path = get_settings().data_dir / "inbox" / Path(body.path).name
        if not path.exists():
            raise HTTPException(400, f"fichier absent de data/inbox : {path.name}")
        video = Video(source_path=str(path), profile_id=profile.id)
    s.add(video)
    s.flush()
    enqueue(s, TaskKind.INGEST, video_id=video.id)
    s.commit()
    return _video_out(video)


@app.get("/videos", response_model=list[VideoOut])
def list_videos(s: SessionDep, limit: int = 20) -> list[VideoOut]:
    return [_video_out(v) for v in s.scalars(select(Video).order_by(Video.id.desc()).limit(limit))]


@app.get("/videos/{video_id}", response_model=VideoDetail)
def video_detail(video_id: int, s: SessionDep) -> VideoDetail:
    v = _get(s, Video, video_id)
    clip_ids = [c.id for c in v.clips]
    tasks = s.scalars(select(Task).where((Task.video_id == v.id) | Task.clip_id.in_(clip_ids)).order_by(Task.id))
    return VideoDetail(**_video_out(v).model_dump(), language=v.language, duration_s=v.duration_s, error=v.error,
                       clips=[_clip_summary(c) for c in v.clips], tasks=[_task_out(t) for t in tasks])


@app.get("/clips", response_model=list[ClipSummary])
def list_clips(s: SessionDep, state: str | None = None) -> list[ClipSummary]:
    q = select(Clip).order_by(Clip.id)
    if state:
        q = q.where(Clip.state == state)
    return [_clip_summary(c) for c in s.scalars(q)]


def _clip_detail(s: Session, c: Clip) -> ClipDetail:
    names = s.scalars(select(Template.name).join(Render, Render.template_id == Template.id)
                      .where(Render.clip_id == c.id))
    meta = {m.platform: {"title": m.title, "description": m.description, "hashtags": m.hashtags,
                         "edited": m.edited} for m in c.metadata_rows}
    return ClipDetail(**_clip_summary(c).model_dump(), hook=c.moment.hook, qa_report=c.qa_report,
                      metadata=meta, renders=list(names))


@app.get("/clips/{clip_id}", response_model=ClipDetail)
def clip_detail(clip_id: int, s: SessionDep) -> ClipDetail:
    return _clip_detail(s, _get(s, Clip, clip_id))


@app.patch("/clips/{clip_id}", response_model=ClipDetail)
def patch_clip(clip_id: int, body: ClipPatch, s: SessionDep) -> ClipDetail:
    c = _get(s, Clip, clip_id)
    if body.state:
        c.state = body.state
    for platform, text in (body.metadata or {}).items():
        row = s.scalar(select(ClipMetadata).where(ClipMetadata.clip_id == c.id, ClipMetadata.platform == platform))
        row = row or ClipMetadata(clip_id=c.id, platform=platform, description="", hashtags=[])
        for field, value in text.model_dump(exclude_none=True).items():
            setattr(row, field, value)
        row.edited = True
        s.add(row)
    s.commit()
    s.refresh(c)
    return _clip_detail(s, c)


@app.get("/clips/{clip_id}/render")
def clip_render(clip_id: int, s: SessionDep, template: str | None = None) -> FileResponse:
    c = _get(s, Clip, clip_id)
    name = template or c.video.profile.template.name
    row = s.scalar(select(Render).join(Template, Render.template_id == Template.id)
                   .where(Render.clip_id == c.id, Template.name == name))
    if row is None or not Path(row.path).exists():
        raise HTTPException(404, "rendu introuvable")
    return FileResponse(row.path, media_type="video/mp4", filename=f"clip-{c.id}-{name}.mp4")


@app.get("/clips/{clip_id}/qa.png")
def clip_qa_sheet(clip_id: int, s: SessionDep) -> FileResponse:
    c = _get(s, Clip, clip_id)
    path = clip_dir(c.video_id, c.id) / "qa.png"
    if not path.exists():
        raise HTTPException(404, "planche de contrôle introuvable")
    return FileResponse(path, media_type="image/png")


@app.post("/clips/{clip_id}/rerender", status_code=202, response_model=TaskOut)
def rerender(clip_id: int, body: RerenderIn, s: SessionDep) -> TaskOut:
    c = _get(s, Clip, clip_id)
    if s.scalar(select(Template).where(Template.name == body.template)) is None:
        raise HTTPException(404, f"modèle de style inconnu : {body.template}")
    task = enqueue(s, TaskKind.RENDER, clip_id=c.id, payload={"template": body.template, "chain": False})
    s.commit()
    return _task_out(task)


@app.post("/clips/{clip_id}/regen-meta", status_code=202, response_model=TaskOut)
def regen_meta(clip_id: int, s: SessionDep) -> TaskOut:
    c = _get(s, Clip, clip_id)
    task = enqueue(s, TaskKind.METADATA, video_id=c.video_id, payload={"clip_ids": [c.id]})
    s.commit()
    return _task_out(task)


@app.get("/tasks", response_model=list[TaskOut])
def list_tasks(s: SessionDep, state: str | None = None, limit: int = 100) -> list[TaskOut]:
    q = select(Task).order_by(Task.id).limit(limit)
    if state:
        q = q.where(Task.state == state)
    return [_task_out(t) for t in s.scalars(q)]


@app.post("/tasks/{task_id}/retry", response_model=TaskOut)
def retry_task(task_id: int, s: SessionDep) -> TaskOut:
    t = _get(s, Task, task_id)
    if t.state != TaskState.FAILED:
        raise HTTPException(409, f"seule une tâche en échec peut être relancée (état : {t.state})")
    t.state, t.attempts, t.not_before, t.error = TaskState.PENDING, 0, None, None
    s.commit()
    return _task_out(t)
```

- [ ] **Step 4 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/api -q`
Expected : PASS (11 tests)

- [ ] **Step 5 : Commit**

```bash
git add clipfactory/api tests/api
git commit -m "feat(api): soumission, suivi, consultation et modification des clips"
```

---

### Task 21 : Ligne de commande `clip`

**Files :**
- Create : `clipfactory/cli.py`, `tests/test_cli.py`

**Interfaces :**
- Consumes : l'API (tâche 20) via httpx ; `get_settings()` (`api_url`, `data_dir`).
- Produces : `app` (Typer), avec les commandes `add`, `status`, `list`, `rerender`, `regen-meta` et `retry`, et `client() -> httpx.Client` (remplaçable dans les tests).

- [ ] **Step 1 : Écrire le test qui échoue**

`tests/test_cli.py` :

```python
import json

import httpx
import pytest
from typer.testing import CliRunner

from clipfactory import cli

runner = CliRunner()


@pytest.fixture
def api(monkeypatch):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path, json.loads(request.content or b"null")))
        if request.url.path == "/videos" and request.method == "POST":
            return httpx.Response(201, json={"id": 7, "state": "queued", "url": None, "title": None, "existing": False})
        if request.url.path == "/videos/7":
            return httpx.Response(200, json={
                "id": 7, "state": "processing", "url": "u", "title": "Vegas", "existing": False, "language": "en",
                "duration_s": 1800, "error": None,
                "clips": [{"id": 3, "video_id": 7, "state": "to_review", "start_s": 1, "end_s": 40, "qa_score": 9,
                           "title_idea": "Pari"}],
                "tasks": [{"id": 1, "kind": "transcribe", "state": "done", "video_id": 7, "clip_id": None,
                           "attempts": 1, "duration_ms": 253000, "error": None, "payload": {}}]})
        return httpx.Response(202, json={"id": 9, "kind": "render", "state": "pending", "video_id": None,
                                         "clip_id": 3, "attempts": 0, "duration_ms": None, "error": None,
                                         "payload": {}})

    monkeypatch.setattr(cli, "client", lambda: httpx.Client(transport=httpx.MockTransport(handler),
                                                            base_url="http://test"))
    return calls


def test_add_url(api):
    result = runner.invoke(cli.app, ["add", "https://youtu.be/abc", "--profile", "default"])
    assert result.exit_code == 0 and "vidéo 7" in result.output
    assert api == [("POST", "/videos", {"url": "https://youtu.be/abc", "profile": "default"})]


def test_add_local_file_copies_into_inbox(api, data_dir, tmp_path):
    src = tmp_path / "talk.mp4"
    src.write_bytes(b"x")
    result = runner.invoke(cli.app, ["add", str(src)])
    assert result.exit_code == 0
    assert (data_dir / "inbox" / "talk.mp4").read_bytes() == b"x"
    assert api[0][2] == {"path": "talk.mp4", "profile": "default"}


def test_add_missing_file(api):
    result = runner.invoke(cli.app, ["add", "/nulle/part.mp4"])
    assert result.exit_code == 1 and api == []


def test_status_shows_clips_and_stage_durations(api):
    result = runner.invoke(cli.app, ["status", "7"])
    assert result.exit_code == 0
    assert "processing" in result.output and "transcribe" in result.output and "253" in result.output
    assert "#3" in result.output and "Pari" in result.output


def test_rerender(api):
    result = runner.invoke(cli.app, ["rerender", "3", "--template", "bold"])
    assert result.exit_code == 0 and api[0] == ("POST", "/clips/3/rerender", {"template": "bold"})
```

- [ ] **Step 2 : Vérifier que le test échoue**

Run : `docker compose run --rm test pytest tests/test_cli.py -q`
Expected : FAIL avec `ImportError: cannot import name 'cli' from 'clipfactory'`

- [ ] **Step 3 : Implémenter**

`clipfactory/cli.py` :

```python
"""Commande `clip` : passe par l'API (docker compose exec api clip …)."""
import shutil
from collections import defaultdict
from pathlib import Path

import httpx
import typer

from clipfactory.settings import get_settings

app = typer.Typer(help="Usine à clips", no_args_is_help=True)


def client() -> httpx.Client:
    return httpx.Client(base_url=get_settings().api_url, timeout=30)


def _call(method: str, path: str, **kwargs) -> dict | list:
    with client() as c:
        r = c.request(method, path, **kwargs)
    if r.status_code >= 400:
        typer.echo(f"erreur {r.status_code} : {r.text}", err=True)
        raise typer.Exit(1)
    return r.json()


@app.command()
def add(source: str, profile: str = typer.Option("default", help="profil (compte ou campagne)")) -> None:
    """Soumet une vidéo (URL, ou fichier local copié dans data/inbox)."""
    if source.startswith(("http://", "https://")):
        body = {"url": source, "profile": profile}
    else:
        src = Path(source)
        if not src.is_file():
            typer.echo(f"fichier introuvable : {src}", err=True)
            raise typer.Exit(1)
        inbox = get_settings().data_dir / "inbox"
        inbox.mkdir(parents=True, exist_ok=True)
        if src.resolve().parent != inbox.resolve():
            shutil.copyfile(src, inbox / src.name)
        body = {"path": src.name, "profile": profile}
    v = _call("POST", "/videos", json=body)
    typer.echo(f"vidéo {v['id']} {'déjà connue' if v['existing'] else 'ajoutée'} : {v['state']}")


@app.command()
def status(video_id: int | None = typer.Argument(None)) -> None:
    """État d'une vidéo (clips et temps par étape), ou des dernières vidéos."""
    if video_id is None:
        for v in _call("GET", "/videos"):
            typer.echo(f"{v['id']:>5}  {v['state']:<11} {v['title'] or v['url'] or ''}")
        return
    v = _call("GET", f"/videos/{video_id}")
    typer.echo(f"vidéo {v['id']} — {v['state']} — {v['title'] or v['url']}")
    if v["error"]:
        typer.echo(f"  erreur : {v['error']}")
    per_stage: dict[str, int] = defaultdict(int)
    for t in v["tasks"]:
        per_stage[t["kind"]] += t["duration_ms"] or 0
    for kind, ms in per_stage.items():
        typer.echo(f"  {kind:<11} {ms / 1000:8.1f} s")
    for c in v["clips"]:
        typer.echo(f"  #{c['id']:<5} {c['state']:<14} {c['qa_score'] if c['qa_score'] is not None else '-':>4}  "
                   f"{c['start_s']:.1f}-{c['end_s']:.1f}s  {c['title_idea']}")


@app.command("list")
def list_clips(state: str = typer.Option("to_review")) -> None:
    """Liste les clips dans un état donné."""
    for c in _call("GET", "/clips", params={"state": state}):
        typer.echo(f"#{c['id']:<5} vidéo {c['video_id']:<5} {c['qa_score']}  {c['title_idea']}")


@app.command()
def rerender(clip_id: int, template: str = typer.Option(..., help="nom du modèle de style")) -> None:
    """Refait le rendu d'un clip avec un autre modèle de style (sans refaire l'analyse)."""
    t = _call("POST", f"/clips/{clip_id}/rerender", json={"template": template})
    typer.echo(f"tâche {t['id']} en file")


@app.command("regen-meta")
def regen_meta(clip_id: int) -> None:
    """Régénère titres, légendes et hashtags d'un clip (les textes retouchés à la main sont gardés)."""
    t = _call("POST", f"/clips/{clip_id}/regen-meta")
    typer.echo(f"tâche {t['id']} en file")


@app.command()
def retry(task_id: int) -> None:
    """Relance une tâche en échec."""
    t = _call("POST", f"/tasks/{task_id}/retry")
    typer.echo(f"tâche {t['id']} : {t['state']}")
```

- [ ] **Step 4 : Vérifier que les tests passent**

Run : `docker compose run --rm test pytest tests/test_cli.py -q`
Expected : PASS (5 tests)

- [ ] **Step 5 : Commit**

```bash
git add clipfactory/cli.py tests/test_cli.py
git commit -m "feat(cli): commande clip (add, status, list, rerender, regen-meta, retry)"
```

---

### Task 22 : Assemblage, test de bout en bout, tests de référence et mesure de performance

**Files :**
- Modify : `compose.yaml`
- Create : `.env.example`, `README.md`, `tests/e2e/__init__.py` (vide), `tests/e2e/test_pipeline_gpu.py`, `tests/reference/__init__.py` (vide), `tests/reference/test_reference_gpu.py`

**Interfaces :**
- Consumes : tout ce qui précède, dont `handlers_for`, `process_one`, `sync_to_db`, `build_plan`, `Detector`, les handlers de chaque étape et `FakeBrain`.
- Produces : la pile complète (`docker compose up -d`) et la vérification des critères de succès 1 à 6 de la spec (§14).

- [ ] **Step 1 : Compléter `compose.yaml`**

Remplacer `compose.yaml` par :

```yaml
x-app: &app
  build: {context: ., dockerfile: docker/app.Dockerfile}
  env_file:
    - path: .env
      required: false
  environment:
    CF_DATABASE_URL: postgresql+psycopg://clip:clip@db:5432/clip
    CF_DATA_DIR: /app/data
  volumes: ["./:/app"]
  depends_on: {db: {condition: service_healthy}}
  restart: unless-stopped

x-gpu: &gpu
  build: {context: ., dockerfile: docker/gpu.Dockerfile}
  volumes: ["./:/app", "model-cache:/root/.cache"]
  depends_on: {db: {condition: service_healthy}}
  deploy:
    resources:
      reservations:
        devices: [{driver: nvidia, count: all, capabilities: [gpu]}]

services:
  db:
    image: postgres:16
    environment: {POSTGRES_USER: clip, POSTGRES_PASSWORD: clip, POSTGRES_DB: clip}
    volumes:
      - pgdata:/var/lib/postgresql/data
      - ./docker/initdb:/docker-entrypoint-initdb.d
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U clip"]
      interval: 5s
      retries: 10
    restart: unless-stopped

  api:
    <<: *app
    command: sh -c "alembic upgrade head && python -m clipfactory.config sync && uvicorn clipfactory.api.app:app --host 0.0.0.0 --port 8000"
    ports: ["127.0.0.1:8000:8000"]

  worker-io:
    <<: *app
    command: python -m clipfactory.workers.run io

  worker-gpu:
    <<: *gpu
    env_file:
      - path: .env
        required: false
    environment:
      CF_DATABASE_URL: postgresql+psycopg://clip:clip@db:5432/clip
      CF_DATA_DIR: /app/data
      NVIDIA_DRIVER_CAPABILITIES: compute,video,utility
    command: python -m clipfactory.workers.run gpu
    restart: unless-stopped

  test:
    <<: *app
    profiles: ["tools"]
    restart: "no"
    env_file: []   # les tests ne lisent jamais le .env de production
    environment:
      CF_DATABASE_URL: postgresql+psycopg://clip:clip@db:5432/clip_test
      CF_TEST_DATABASE_URL: postgresql+psycopg://clip:clip@db:5432/clip_test
      CF_DATA_DIR: /app/data

  test-gpu:
    <<: *gpu
    profiles: ["tools"]
    environment:
      CF_DATABASE_URL: postgresql+psycopg://clip:clip@db:5432/clip_test
      CF_TEST_DATABASE_URL: postgresql+psycopg://clip:clip@db:5432/clip_test
      CF_DATA_DIR: /app/data
      NVIDIA_DRIVER_CAPABILITIES: compute,video,utility

volumes:
  pgdata: {}
  model-cache: {}
```

`.env.example` :

```bash
# Cerveau : claude_code (abonnement Pro/Max, usage personnel uniquement) ou anthropic_api (clé API)
CF_BRAIN_BACKEND=claude_code
CF_BRAIN_MODEL=claude-opus-5-5
# Garde du quota pour ton usage interactif de Claude Code
CF_BRAIN_MAX_CALLS_PER_HOUR=30
# Jeton de `claude setup-token` (si CF_BRAIN_BACKEND=claude_code)
CLAUDE_CODE_OAUTH_TOKEN=
# Clé API Anthropic (si CF_BRAIN_BACKEND=anthropic_api)
ANTHROPIC_API_KEY=
# Encodage : x264 (qualité, par défaut) ou nvenc (vitesse, GPU)
CF_ENCODER=x264
CF_WHISPER_MODEL=large-v3
CF_RETENTION_DAYS=30
```

- [ ] **Step 2 : Écrire le test de bout en bout et les tests de référence**

`tests/e2e/test_pipeline_gpu.py` :

```python
"""Bout en bout, dans un seul processus : ingest → … → qa sur un extrait réel, avec un cerveau simulé
qui choisit un moment d'après la transcription (CF_E2E_REAL_BRAIN=1 pour utiliser le vrai cerveau)."""
import json
import os
import re
import shutil
import time
from pathlib import Path

import pytest

from clipfactory.config import sync_to_db
from clipfactory.db.models import Clip, ClipMetadata, ClipState, Profile, TaskKind, Video, VideoState
from clipfactory.media import probe
from clipfactory.pipeline import metadata as metadata_mod
from clipfactory.pipeline import select as select_mod
from clipfactory.pipeline.registry import handlers_for
from clipfactory.queue import enqueue
from clipfactory.storage import clip_dir
from clipfactory.workers.run import process_one
from tests.helpers import FakeBrain

FIXTURE = Path("/app/data/fixtures/fr_short.mp4")
pytestmark = [pytest.mark.gpu, pytest.mark.skipif(not FIXTURE.exists(), reason="fixture locale absente")]


class TranscriptAwareBrain(FakeBrain):
    """Choisit, dans les mots horodatés de la transcription, un passage de 22 s au moins qui finit sur une
    phrase ; renvoie des métadonnées minimales pour chaque clip demandé."""

    def __init__(self, data_dir: Path):
        super().__init__([])
        self.data_dir = data_dir

    def complete_json(self, prompt, schema):
        from clipfactory.brain.base import BrainResult

        self.prompts.append(prompt)
        if "clip_id" in json.dumps(schema):
            ids = [int(i) for i in re.findall(r'"clip_id": (\d+)', prompt)]
            data = {"clips": [{"clip_id": i, **{p: {"title": "Titre", "description": "Légende", "hashtags": ["#ia"]}
                                                 for p in ("tiktok", "youtube", "instagram")}} for i in ids]}
        else:
            transcript = next(self.data_dir.glob("videos/*/transcript.json"))
            words = json.loads(transcript.read_text())["words"]
            start = words[0]["s"]
            end = next((w["e"] for w in words if w["e"] - start >= 22 and w["w"].strip()[-1:] in ".?!"),
                       next(w["e"] for w in words if w["e"] - start >= 22))
            data = {"moments": [{"start": start, "end": end, "score": 9, "hook": "h", "reason": "r",
                                 "title_idea": "Arrête de structurer tes prompts", "flags": []}]}
        return BrainResult(data=data, model=self.model, duration_ms=1)


def test_full_pipeline(sf, data_dir, monkeypatch):
    if os.environ.get("CF_E2E_REAL_BRAIN") != "1":
        brain = TranscriptAwareBrain(data_dir)
        monkeypatch.setattr(select_mod, "get_brain", lambda settings: brain)
        monkeypatch.setattr(metadata_mod, "get_brain", lambda settings: brain)
    (data_dir / "inbox").mkdir(parents=True)
    shutil.copy(FIXTURE, data_dir / "inbox" / "fr_short.mp4")
    with sf() as s:
        sync_to_db(s, Path("/app/config"))
        profile = s.query(Profile).filter_by(name="default").one()
        video = Video(source_path=str(data_dir / "inbox" / "fr_short.mp4"), profile_id=profile.id)
        s.add(video)
        s.flush()
        enqueue(s, TaskKind.INGEST, video_id=video.id)
        s.commit()
        video_id = video.id
    handlers = {**handlers_for("io"), **handlers_for("gpu")}
    t0 = time.monotonic()
    while process_one(sf, set(handlers), handlers, lease_s=600):
        pass
    print(f"pipeline complet en {time.monotonic() - t0:.0f} s")
    with sf() as s:
        video = s.get(Video, video_id)
        assert video.state == VideoState.DONE, video.error
        clips = s.query(Clip).filter_by(video_id=video_id).all()
        assert clips
        for clip in clips:
            assert clip.state in (ClipState.TO_REVIEW, ClipState.AUTO_REJECTED), clip.qa_report
            info = probe(clip_dir(video_id, clip.id) / "renders" / "classic.mp4")
            assert (info.width, info.height) == (1080, 1920)
            assert (clip_dir(video_id, clip.id) / "qa.png").exists()
            assert s.query(ClipMetadata).filter_by(clip_id=clip.id).count() == 3
            assert clip.qa_report["checks"]["cut_start"] and clip.qa_report["checks"]["cut_end"]
```

`tests/reference/test_reference_gpu.py` :

```python
"""Non-régression sur des plans réels validés à l'œil pendant le prototype (spec §13, critère de succès 2)."""
from pathlib import Path

import numpy as np
import pytest

from clipfactory.config import FramingParams
from clipfactory.media import probe, read_frames
from clipfactory.pipeline.analyze.cuts import detect_shots
from clipfactory.pipeline.analyze.detect import Detector
from clipfactory.pipeline.analyze.handler import _ocr
from clipfactory.pipeline.analyze.plan import analysis_size, build_plan

FIXTURES = Path("/app/data/fixtures")
pytestmark = pytest.mark.gpu


def plan_of(path):
    info = probe(path)
    aw, ah = analysis_size(info.width, info.height)
    frames = read_frames(path, 0, info.duration, aw, ah)
    dets = Detector(Path("/app/data/models")).detect(frames)
    return build_plan(frames, dets, detect_shots(frames), _ocr(), FramingParams(), src_w=info.width,
                      src_h=info.height, fps=info.fps, fps_str=info.fps_str, start=0, end=info.duration)


def per_frame(plan, attr):
    out = []
    for shot in plan.shots:
        out += getattr(shot, attr)
    return out


@pytest.mark.skipif(not (FIXTURES / "vlog_pullup.mp4").exists(), reason="fixture absente")
def test_pullups_show_one_person_and_conversation_is_split():
    plan = plan_of(FIXTURES / "vlog_pullup.mp4")
    layout = per_frame(plan, "layout")
    fps = plan.fps
    pullups = layout[int(52 * fps):int(71 * fps)]
    assert sum(L in ("S0", "S1") for L in pullups) >= 0.9 * len(pullups)   # Sara seule pendant les tractions
    talk = layout[int(24 * fps):int(34 * fps)]
    assert sum(L == "STACK" for L in talk) >= 0.7 * len(talk)             # écran partagé pendant la discussion
    assert plan.fallback_ratio() < 0.2


@pytest.mark.skipif(not (FIXTURES / "fr_short.mp4").exists(), reason="fixture absente")
def test_burned_in_text_triggers_zoom_only_where_it_appears():
    plan = plan_of(FIXTURES / "fr_short.mp4")
    zoom = np.array(per_frame(plan, "zoom"))
    fps = plan.fps
    during = zoom[int(4.3 * fps):int(6.5 * fps)]     # « lui donner les bonnes instructions »
    assert (during < plan.src_h).mean() >= 0.8
    after = zoom[int(12 * fps):int(20 * fps)]         # plans sans texte incrusté
    assert (after == plan.src_h).mean() >= 0.9
```

- [ ] **Step 3 : Lancer toute la suite**

Run :

```bash
docker compose build
docker compose run --rm test pytest -q
docker compose run --rm test-gpu pytest -m gpu -q -s
```

Expected : tous les tests hors GPU passent ; les tests `gpu` passent aussi, y compris `test_full_pipeline` qui affiche `pipeline complet en … s`.

Si un test de référence échoue, **ne pas modifier le seuil pour le faire passer**. Ouvrir la vidéo de contrôle, puis comparer avec `prototype/experiments/track.py`, qui a produit le résultat validé. Rapporter l'écart avant de toucher aux paramètres.

- [ ] **Step 4 : Démarrer la pile et vérifier les critères de succès sur une vraie vidéo**

```bash
cp .env.example .env    # puis renseigner CLAUDE_CODE_OAUTH_TOKEN (généré par `claude setup-token` sur l'hôte)
docker compose up -d --build
docker compose exec api clip add "https://www.youtube.com/watch?v=tgBuhRQ1gc4" --profile default
docker compose exec api clip status 1      # à relancer jusqu'à l'état done
```

Vérifications, dans l'ordre des critères de la spec :

1. **Critère 1** : `clip status 1` affiche des clips `to_review`. Pour chacun, `curl -s localhost:8000/clips/<id> | jq '.metadata | keys'` renvoie les 3 plateformes, et `qa.png` existe.
2. **Critère 2** : visionner chaque rendu (`data/videos/1/clips/*/renders/classic.mp4`) et sa planche. Aucune coupe ne doit tomber au milieu d'un mot, aucun panneau ne doit être vide, et les tractions doivent être cadrées sur Sara seule si ce moment a été retenu.
3. **Critère 3** : `docker compose exec api clip rerender <clip> --template classic`. Seule une tâche `render` apparaît dans `curl -s "localhost:8000/tasks?state=done" | jq '.[-1].kind'`.
4. **Critère 4** : mettre temporairement `CF_BRAIN_MAX_CALLS_PER_HOUR=0` dans `.env`, relancer `docker compose up -d worker-io`, puis soumettre une vidéo. La tâche `select` doit passer en `waiting_quota`. Remettre la valeur à 30 : la tâche repart d'elle-même au plus tard une heure après.
5. **Critère 5** : pendant un rendu, lancer `docker compose kill worker-gpu`, puis `docker compose up -d worker-gpu`. La tâche doit être reprise après l'expiration du bail (10 min), sans doublon dans `render`.
6. **Critère 6** : dans `clip status 1`, la somme des durées par étape doit être inférieure ou égale à 900 s pour les 30 minutes de vidéo. Si elle dépasse, essayer `CF_ENCODER=nvenc`, puis `CF_WHISPER_MODEL=large-v3-turbo`, et remesurer.

Reporter les mesures réelles, étape par étape, dans la section « Performances mesurées » du README.

- [ ] **Step 5 : Écrire le README**

`README.md` :

````markdown
# Usine à clips

Transforme une vidéo longue en clips verticaux 9:16 sous-titrés, avec titre, légende et hashtags pour
TikTok, YouTube Shorts et Instagram Reels. Tout tourne en local dans Docker, sur le GPU.

## Installation

1. NVIDIA Container Toolkit installé (le GPU doit être visible dans Docker).
2. `cp .env.example .env`, puis :
   - cerveau par abonnement (usage personnel) : lancer `claude setup-token` sur l'hôte et coller le jeton dans
     `CLAUDE_CODE_OAUTH_TOKEN` ;
   - ou `CF_BRAIN_BACKEND=anthropic_api` et `ANTHROPIC_API_KEY=…` (obligatoire si l'outil est proposé à d'autres).
3. `docker compose up -d --build`

## Utilisation

```bash
alias clip='docker compose exec api clip'
clip add "https://www.youtube.com/watch?v=…" --profile default   # ou un fichier local
clip status            # dernières vidéos
clip status 1          # clips et temps par étape
clip list --state to_review
clip rerender 12 --template classic
clip regen-meta 12
clip retry 34
```

Les clips sont dans `data/videos/<vidéo>/clips/<clip>/renders/<modèle>.mp4` ; l'API est sur http://localhost:8000/docs.

## Configuration

- `config/profiles/*.yaml` : un profil par compte ou campagne (modèle de style, plateformes, règles de sélection,
  hashtags et mentions imposés).
- `config/templates/*.yaml` : modèles de style des sous-titres.
- `config/platforms.yaml` : limites de chaque plateforme (sources en commentaire).
- `config/framing.yaml` : seuils de cadrage.
- `prompts/<étape>/vN.md` : prompts versionnés ; la version est enregistrée sur chaque résultat.

## Tests

```bash
docker compose run --rm test pytest -q                 # sans GPU
docker compose run --rm test-gpu pytest -m gpu -q      # GPU, avec les fixtures locales de data/fixtures
```

## Performances mesurées

| Étape | Durée (vidéo de 30 min) |
|---|---|
| (à remplir avec les mesures de `clip status`) | |
````

La section « Performances mesurées » se remplit avec les mesures de l'étape 4. Ne pas committer de ligne « à remplir » : remplacer toute cette ligne par les durées relevées.

- [ ] **Step 6 : Commit**

```bash
git add compose.yaml .env.example README.md tests/e2e tests/reference
git commit -m "feat: assemblage de la pile, tests de bout en bout et de référence"
```
