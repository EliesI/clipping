# Éditeur de montage avec rendu final — plan d'implémentation

> **Pour les agents :** sous-compétence REQUISE : superpowers:subagent-driven-development (recommandé) ou superpowers:executing-plans pour exécuter ce plan tâche par tâche. Les étapes utilisent des cases à cocher (`- [ ]`).

**Objectif :** un éditeur web (Next.js) dont chaque retouche — bornes, cadrage, mots, style, titre, bandes, B-roll, musique — est enregistrée en base et appliquée par le moteur au rendu final, avec un aperçu des sous-titres identique au rendu.

**Architecture :** le « montage » d'un clip est un document JSON validé (pydantic) stocké dans une table `clip_edit` avec un numéro de version. Une fonction `prepare()` calcule la version effective d'un clip (plan découpé et recadré, mots corrigés, modèle surchargé, fichier ASS) ; elle sert à la fois au rendu (worker) et à l'aperçu (API). L'éditeur Next.js dessine le cadrage sur un canvas avec les mêmes formules que le moteur et affiche l'ASS renvoyé par l'API avec JASSUB (libass en WebAssembly).

**Pile technique :** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, pydantic 2, ffmpeg/libass, numpy, OpenCV ; Next.js 16 (App Router) + React 19 + TypeScript, Vitest, JASSUB 2.5 ; Docker Compose ; Playwright (image Docker) pour le test de bout en bout.

**Spec :** `docs/superpowers/specs/2026-10-02-editeur-montage-design.md`

## Contraintes globales

- Tout tourne dans Docker : tests Python via `docker compose run --rm -T test pytest -q …`, tests web via `docker compose run --rm -T web npm test`.
- Tous les textes visibles (interface, messages d'erreur de l'API, commentaires) sont en français.
- Commits au format `type(scope): description`, courts ; aucune mention de Claude ni lien de session.
- Ne jamais `git push`.
- Ports liés à 127.0.0.1 uniquement : API `127.0.0.1:8000`, éditeur `127.0.0.1:3000`.
- Bornes : au plus **30 s** au-delà des bornes du clip d'origine de chaque côté ; durée d'un clip monté entre **5 et 180 s**.
- Fichiers importés : B-roll (image ou vidéo) **≤ 200 Mo**, musique **≤ 50 Mo** ; type vérifié à l'import.
- Rangement : fichiers importés dans `data/videos/<vidéo>/clips/<clip>/assets/` ; aucun autre dossier de sortie.
- Enregistrement automatique **2 s** après la dernière retouche ; aperçu ASS régénéré **150 ms** après la dernière retouche.
- Un clip monté n'est jamais rejeté automatiquement par le contrôle : il reste `to_review`, les échecs deviennent des avertissements.
- Refaire un rendu monté ne consomme aucun crédit (pas de logique de crédit dans ce sous-projet).
- Après toute modification du code Python, redémarrer `api`, `worker-gpu`, `worker-io` avant un essai réel (pas de rechargement à chaud).

## Points d'attention de la revue

1. **Vidéo source supprimée (rétention)** : l'éditeur doit s'ouvrir en lecture seule avec un message, et `POST …/montage/render` doit répondre 409 — test dans la tâche 8.
2. **Fichier importé effacé du disque après avoir été placé dans le montage** : le rendu doit échouer avec un message clair (« fichier importé introuvable ») et l'enregistrement doit répondre 422 — tests dans les tâches 1 et 7.
3. **Musique plus courte que son intervalle, ou départ au-delà de sa durée** : le reste de l'intervalle est silencieux, sans erreur ni décalage du son — test dans la tâche 6.
4. **Bornes élargies au-delà du début ou de la fin de la vidéo source** : refus 422 (pas de bornes négatives, pas de fin après la durée) — test dans la tâche 1.
5. **Mot corrigé déplacé hors des bornes, ou mot masqué** : il disparaît des sous-titres et de l'accroche sans casser la cascade — test dans la tâche 3.

---

## Structure des fichiers

| Fichier | Rôle |
|---|---|
| `clipfactory/montage/__init__.py` | paquet |
| `clipfactory/montage/model.py` | modèle `Montage` (pydantic) et `check_montage()` (cohérence par rapport au clip) |
| `clipfactory/montage/store.py` | lecture/écriture versionnée en base (`get_montage`, `save_montage`, `clear_montage`) |
| `clipfactory/montage/apply.py` | version effective : `plan_range`, `covers`, `slice_plan`, `apply_framing`, `effective_words`, `effective_template`, `effective_title` |
| `clipfactory/db/models.py` | + table `ClipEdit` |
| `clipfactory/migrations/versions/9b2f6c1d4e70_clip_edit.py` | migration |
| `clipfactory/pipeline/render/subtitles.py` | + bandes dans l'ASS |
| `clipfactory/pipeline/render/prepare.py` | `prepare()` : entrées du rendu partagées par le worker et l'aperçu |
| `clipfactory/pipeline/render/broll.py` | calque B-roll (image ou vidéo, cover/contain) |
| `clipfactory/pipeline/render/audio.py` | graphe audio : voix, effets, musiques avec baisse sous la voix, son du B-roll |
| `clipfactory/pipeline/render/encode.py` | `render_clip` reçoit B-roll et calques audio |
| `clipfactory/pipeline/render/handler.py` | rendu via `prepare()` + montage |
| `clipfactory/pipeline/analyze/handler.py` | plage analysée élargie au montage |
| `clipfactory/pipeline/graph.py` | analyze → render avec la charge utile transmise |
| `clipfactory/pipeline/qa.py` | contrôle informatif pour un clip monté |
| `clipfactory/api/editor.py` | routes de l'éditeur |
| `clipfactory/api/app.py` | branchement des routes ; retrait du prototype |
| `docker/web.Dockerfile`, `compose.yaml` | service `web` (Next.js) et service `e2e` |
| `web/` | application Next.js (éditeur) |
| `tests/montage/…`, `tests/api/test_editor_api.py`, `tests/pipeline/render/test_broll.py`, `tests/pipeline/render/test_audio.py` | tests Python |
| `web/src/**/*.test.ts` | tests Vitest |
| `web/e2e/test_editor.py` | test de bout en bout (Playwright, manuel sur la pile de dev) |

---

### Tâche 1 : modèle du montage et validation

**Fichiers :**
- Créer : `clipfactory/montage/__init__.py`, `clipfactory/montage/model.py`
- Test : `tests/montage/__init__.py`, `tests/montage/test_model.py`

**Interfaces :**
- Produit : `Montage`, `Trim`, `FramingSegment`, `WordEdit`, `StyleEdit`, `TitleEdit`, `Band`, `Broll`, `Music` ; constantes `MAX_EXTEND_S = 30.0`, `MIN_DURATION_S = 5.0`, `MAX_DURATION_S = 180.0` ; `check_montage(m, *, clip_start, clip_end, source_duration, stack_spans, templates, assets) -> list[str]` (liste vide = valide) ; `deep_merge(base: dict, over: dict) -> dict`.

- [ ] **Étape 1 : écrire les tests qui échouent**

```python
# tests/montage/test_model.py
import pytest
from pydantic import ValidationError

from clipfactory.montage.model import Montage, check_montage, deep_merge

TEMPLATES = {"classic": {}, "minimal": {"uppercase": False}}


def base(**over):
    data = {"trim": {"start": 100.0, "end": 140.0}, "style": {"template": "classic"}}
    data.update(over)
    return Montage.model_validate(data)


def check(m, **kw):
    args = dict(clip_start=100.0, clip_end=140.0, source_duration=600.0, stack_spans=[(100.0, 110.0)],
                templates=TEMPLATES, assets={"musique.mp3", "plan.mp4"})
    args.update(kw)
    return check_montage(m, **args)


def test_minimal_montage_is_valid():
    assert check(base()) == []


def test_json_word_keys_become_ints():
    m = Montage.model_validate({"trim": {"start": 100, "end": 140}, "style": {"template": "classic"},
                                "words": {"12": {"text": "bonjour"}}})
    assert list(m.words) == [12]


@pytest.mark.parametrize("trim,needle", [
    ({"start": 60.0, "end": 140.0}, "30 s"),        # 40 s avant le début d'origine
    ({"start": 100.0, "end": 103.0}, "5 et 180"),    # trop court
    ({"start": -5.0, "end": 20.0}, "source"),        # avant le début de la vidéo
    ({"start": 590.0, "end": 610.0}, "source"),      # après la fin de la vidéo
])
def test_trim_rules(trim, needle):
    errors = check(base(trim=trim), clip_start=0.0 if trim["start"] < 0 else 100.0,
                   clip_end=20.0 if trim["start"] < 0 else (600.0 if trim["start"] > 500 else 140.0))
    assert any(needle in e for e in errors), errors


def test_items_must_have_positive_duration():
    with pytest.raises(ValidationError):
        base(bands=[{"text": "x", "start": 110, "end": 110, "y": 100}])


def test_overlapping_framing_segments_and_items_outside_trim():
    m = base(framing=[{"start": 100, "end": 120, "layout": "FIT"}, {"start": 115, "end": 130, "x": 0.4}],
             bands=[{"text": "titre", "start": 135, "end": 150, "y": 200}])
    errors = check(m)
    assert any("chevauchent" in e for e in errors) and any("bande 1" in e for e in errors)


def test_stack_only_where_two_people_were_detected():
    ok = base(framing=[{"start": 101, "end": 109, "layout": "STACK"}])
    bad = base(framing=[{"start": 112, "end": 118, "layout": "STACK"}])
    assert check(ok) == [] and any("écran partagé" in e for e in check(bad))


def test_unknown_template_override_and_asset():
    m = base(style={"template": "nope"})
    assert any("nope" in e for e in check(m))
    m = base(style={"template": "classic", "overrides": {"taille": 3}})
    assert any("taille" in e for e in check(m))
    m = base(style={"template": "classic", "overrides": {"size": "énorme"}})
    assert any("size" in e for e in check(m))
    m = base(music=[{"asset": "absent.mp3", "start": 100, "end": 130}])
    assert any("absent.mp3" in e for e in check(m))


def test_deep_merge_keeps_untouched_nested_fields():
    assert deep_merge({"a": 1, "t": {"x": 1, "y": 2}}, {"t": {"y": 3}}) == {"a": 1, "t": {"x": 1, "y": 3}}
```

- [ ] **Étape 2 : lancer les tests, vérifier l'échec**

Lancer : `docker compose run --rm -T test pytest -q tests/montage/test_model.py`
Attendu : ÉCHEC (`ModuleNotFoundError: clipfactory.montage`).

- [ ] **Étape 3 : implémenter**

```python
# clipfactory/montage/__init__.py
```

```python
# clipfactory/montage/model.py
"""Montage d'un clip : uniquement les écarts à l'automatique, en temps source (spec éditeur §5)."""
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, model_validator

from clipfactory.config import TemplateConfig

MAX_EXTEND_S = 30.0
MIN_DURATION_S = 5.0
MAX_DURATION_S = 180.0
HEX = r"^#[0-9A-Fa-f]{6}$"
Layout = Literal["S0", "S1", "DUO", "STACK", "FIT"]


class _Span(BaseModel):
    start: float
    end: float

    @model_validator(mode="after")
    def positive(self):
        if self.end <= self.start:
            raise ValueError("la fin doit être après le début")
        return self


class Trim(_Span):
    pass


class FramingSegment(_Span):
    layout: Layout | None = None
    x: float | None = Field(None, ge=0, le=1)
    zoom: int | None = Field(None, gt=0)


class WordEdit(BaseModel):
    text: str | None = Field(None, max_length=60)
    start: float | None = None
    end: float | None = None
    hidden: bool = False


class StyleEdit(BaseModel):
    template: str
    overrides: dict[str, Any] = {}


class TitleEdit(BaseModel):
    text: str | None = Field(None, max_length=200)
    enabled: bool | None = None


class Band(_Span):
    text: str = Field(min_length=1, max_length=200)
    y: int = Field(ge=0, le=1920)
    font: str = "Montserrat ExtraBold"
    bold: bool = False
    size: int = Field(64, ge=12, le=300)
    color: str = Field("#FFFFFF", pattern=HEX)
    background: str = Field("#000000", pattern=HEX)
    padding: int = Field(18, ge=0, le=80)
    full_width: bool = True


class Broll(_Span):
    asset: str
    fit: Literal["cover", "contain"] = "cover"
    sound: bool = False
    offset: float = Field(0.0, ge=0)


class Music(_Span):
    asset: str
    offset: float = Field(0.0, ge=0)
    volume: float = Field(0.25, ge=0, le=1)


class Montage(BaseModel):
    trim: Trim
    framing: list[FramingSegment] = []
    words: dict[int, WordEdit] = {}
    style: StyleEdit
    title: TitleEdit = TitleEdit()
    hook_keyword: str | None = Field(None, max_length=60)
    bands: list[Band] = []
    broll: list[Broll] = []
    music: list[Music] = []
    voice_volume: float = Field(1.0, ge=0, le=1.5)


def deep_merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def check_montage(m: Montage, *, clip_start: float, clip_end: float, source_duration: float,
                  stack_spans: list[tuple[float, float]], templates: dict[str, dict], assets: set[str]) -> list[str]:
    """Cohérence du montage par rapport au clip, à sa vidéo et aux fichiers importés. Liste vide = valide."""
    errors: list[str] = []
    t = m.trim
    if t.start < clip_start - MAX_EXTEND_S - 1e-6 or t.end > clip_end + MAX_EXTEND_S + 1e-6:
        errors.append(f"les bornes ne peuvent pas dépasser de plus de {MAX_EXTEND_S:g} s celles du clip d'origine")
    if t.start < 0 or t.end > source_duration + 1e-6:
        errors.append("les bornes sortent de la vidéo source")
    if not MIN_DURATION_S <= t.end - t.start <= MAX_DURATION_S:
        errors.append(f"la durée du clip doit être entre {MIN_DURATION_S:g} et {MAX_DURATION_S:g} s")
    segs = sorted(m.framing, key=lambda s: s.start)
    for a, b in zip(segs, segs[1:]):
        if b.start < a.end - 1e-6:
            errors.append(f"les segments de cadrage {a.start:.2f}–{a.end:.2f} et {b.start:.2f}–{b.end:.2f} se chevauchent")
    for s in segs:
        if s.layout == "STACK" and not any(lo - 1e-6 <= s.start and s.end <= hi + 1e-6 for lo, hi in stack_spans):
            errors.append(f"écran partagé impossible entre {s.start:.2f} et {s.end:.2f} s : une seule personne détectée")
    for kind, items in (("bande", m.bands), ("B-roll", m.broll), ("musique", m.music)):
        for i, it in enumerate(items, 1):
            if it.start < t.start - 1e-6 or it.end > t.end + 1e-6:
                errors.append(f"{kind} {i} : hors des bornes du clip")
    for it in [*m.broll, *m.music]:
        if it.asset not in assets:
            errors.append(f"fichier importé introuvable : {it.asset}")
    if m.style.template not in templates:
        errors.append(f"modèle de style inconnu : {m.style.template}")
    else:
        unknown = sorted(set(m.style.overrides) - set(TemplateConfig.model_fields))
        if unknown:
            errors.append(f"réglages de style inconnus : {', '.join(unknown)}")
        else:
            try:
                TemplateConfig.model_validate(deep_merge(templates[m.style.template], m.style.overrides))
            except ValidationError as e:
                fields = sorted({str(err["loc"][0]) for err in e.errors()})
                errors.append(f"réglages de style invalides : {', '.join(fields)}")
    return errors
```

- [ ] **Étape 4 : lancer les tests, vérifier le succès**

Lancer : `docker compose run --rm -T test pytest -q tests/montage/test_model.py`
Attendu : tous PASS. Créer aussi `tests/montage/__init__.py` (vide) si la collecte l'exige.

- [ ] **Étape 5 : commit**

```bash
git add clipfactory/montage tests/montage
git commit -m "feat(montage): modèle du montage et règles de cohérence"
```

---

### Tâche 2 : table `clip_edit` et enregistrement versionné

**Fichiers :**
- Modifier : `clipfactory/db/models.py` (ajouter `ClipEdit` après `Clip`)
- Créer : `clipfactory/migrations/versions/9b2f6c1d4e70_clip_edit.py`, `clipfactory/montage/store.py`
- Test : `tests/montage/test_store.py`

**Interfaces :**
- Consomme : `Montage` (tâche 1).
- Produit : `VersionConflict(Exception)` ; `get_montage(s, clip_id) -> tuple[Montage | None, int]` (version 0 si aucun) ; `save_montage(s, clip_id, montage, expected_version) -> int` ; `clear_montage(s, clip_id, expected_version) -> int`.

- [ ] **Étape 1 : écrire les tests qui échouent**

```python
# tests/montage/test_store.py
import pytest

from clipfactory.db.models import Clip, Moment
from clipfactory.montage.model import Montage
from clipfactory.montage.store import VersionConflict, clear_montage, get_montage, save_montage


def make_clip(session, video):
    m = Moment(video_id=video.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="T",
               flags=[], selected=True, prompt_version="select/v1")
    c = Clip(video_id=video.id, moment=m, start_s=0.0, end_s=30.0)
    session.add(c)
    session.flush()
    return c


M = Montage.model_validate({"trim": {"start": 0, "end": 30}, "style": {"template": "classic"}})


def test_save_then_read_and_versions(session, video):
    c = make_clip(session, video)
    assert get_montage(session, c.id) == (None, 0)
    assert save_montage(session, c.id, M, expected_version=0) == 1
    again = M.model_copy(update={"hook_keyword": "amour"})
    assert save_montage(session, c.id, again, expected_version=1) == 2
    montage, version = get_montage(session, c.id)
    assert version == 2 and montage.hook_keyword == "amour"


def test_stale_version_is_refused(session, video):
    c = make_clip(session, video)
    save_montage(session, c.id, M, expected_version=0)
    with pytest.raises(VersionConflict):
        save_montage(session, c.id, M, expected_version=0)


def test_clear_returns_to_automatic(session, video):
    c = make_clip(session, video)
    save_montage(session, c.id, M, expected_version=0)
    assert clear_montage(session, c.id, expected_version=1) == 2
    assert get_montage(session, c.id) == (None, 2)
```

- [ ] **Étape 2 : lancer, vérifier l'échec**

Lancer : `docker compose run --rm -T test pytest -q tests/montage/test_store.py`
Attendu : ÉCHEC (`ModuleNotFoundError: clipfactory.montage.store`).

- [ ] **Étape 3 : implémenter**

Dans `clipfactory/db/models.py`, après la classe `Clip` :

```python
class ClipEdit(Base):
    """Montage d'un clip (retouches de l'éditeur) ; `data` vide = retour à l'automatique."""
    __tablename__ = "clip_edit"
    id: Mapped[int] = mapped_column(primary_key=True)
    clip_id: Mapped[int] = mapped_column(ForeignKey("clip.id", ondelete="CASCADE"), unique=True)
    version: Mapped[int] = mapped_column(default=0)
    data: Mapped[dict[str, Any] | None]
    updated_at: Mapped[datetime] = _now_col()
```

(`_now_col`, `Any`, `datetime` sont déjà importés dans ce fichier ; vérifier avec `grep -n "_now_col\|^from typing\|^from datetime" clipfactory/db/models.py`.)

```python
# clipfactory/migrations/versions/9b2f6c1d4e70_clip_edit.py
"""clip_edit

Revision ID: 9b2f6c1d4e70
Revises: 7a1d4c2e9b10
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '9b2f6c1d4e70'
down_revision = '7a1d4c2e9b10'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'clip_edit',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('clip_id', sa.Integer(), nullable=False),
        sa.Column('version', sa.Integer(), nullable=False),
        sa.Column('data', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['clip_id'], ['clip.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('clip_id'),
    )


def downgrade() -> None:
    op.drop_table('clip_edit')
```

(Vérifier que le type JSON des autres colonnes de la migration initiale est bien `postgresql.JSONB` et que `updated_at` suit `_now_col` : `grep -n "JSONB\|server_default" clipfactory/migrations/versions/c3ef37b8d910_initial.py | head`. Adapter si besoin pour que le test de cohérence modèles/migrations existant reste vert.)

```python
# clipfactory/montage/store.py
"""Lecture et écriture versionnées du montage d'un clip (concurrence optimiste)."""
from sqlalchemy import select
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
    s.add(row)
    s.flush()
    return row.version


def save_montage(s: Session, clip_id: int, montage: Montage, expected_version: int) -> int:
    return _write(s, clip_id, montage.model_dump(mode="json"), expected_version)


def clear_montage(s: Session, clip_id: int, expected_version: int) -> int:
    return _write(s, clip_id, None, expected_version)
```

- [ ] **Étape 4 : lancer les tests (dont le test de migrations existant)**

Lancer : `docker compose run --rm -T test pytest -q tests/montage tests/db`
Attendu : tous PASS.

- [ ] **Étape 5 : commit**

```bash
git add clipfactory/db/models.py clipfactory/migrations/versions/9b2f6c1d4e70_clip_edit.py clipfactory/montage/store.py tests/montage/test_store.py
git commit -m "feat(montage): table clip_edit et enregistrement versionné"
```

---

### Tâche 3 : version effective d'un clip (plan, mots, modèle, titre)

**Fichiers :**
- Créer : `clipfactory/montage/apply.py`
- Test : `tests/montage/test_apply.py`

**Interfaces :**
- Consomme : `Montage`, `deep_merge` (tâche 1) ; `ClipPlan`, `ShotPlan` (`clipfactory/pipeline/analyze/plan.py`) ; `Word`, `words_between` (`clipfactory/pipeline/words.py`) ; `TemplateConfig`.
- Produit :
  - `plan_range(clip_start: float, clip_end: float, montage: Montage | None) -> tuple[float, float]`
  - `covers(plan: ClipPlan, start: float, end: float) -> bool`
  - `slice_plan(plan: ClipPlan, start: float, end: float) -> ClipPlan`
  - `apply_framing(plan: ClipPlan, segments: list[FramingSegment]) -> ClipPlan`
  - `stack_spans(plan: ClipPlan) -> list[tuple[float, float]]`
  - `effective_words(all_words: list[Word], montage: Montage | None, start: float, end: float) -> list[Word]`
  - `effective_template(base: dict, montage: Montage | None) -> TemplateConfig`
  - `effective_title(auto_title: str, montage: Montage | None) -> str | None`
  - `effective_keyword(auto_keyword: str | None, montage: Montage | None) -> str | None`

- [ ] **Étape 1 : écrire les tests qui échouent**

```python
# tests/montage/test_apply.py
from clipfactory.montage.apply import (
    apply_framing, covers, effective_template, effective_title, effective_words, plan_range, slice_plan, stack_spans,
)
from clipfactory.montage.model import FramingSegment, Montage
from clipfactory.pipeline.analyze.plan import ClipPlan, ShotPlan


def plan_100_110():
    # 10 s à 10 im/s : plan A (S0, 4 s) puis plan B (STACK possible, 6 s)
    a = ShotPlan(a=0, b=40, layout=["S0"] * 40, x=[0.3] * 40, zoom=[1080] * 40, tops=[[0.2] * 40])
    b = ShotPlan(a=40, b=100, layout=["S0"] * 60, x=[0.5] * 60, zoom=[1080] * 60,
                 sx=[[0.2] * 60, [0.8] * 60], sy=[[0.3] * 60] * 2, size=[0.1, 0.1], tops=[[0.2] * 60, [0.2] * 60])
    return ClipPlan(start=100.0, end=110.0, fps=10.0, fps_str="10/1", src_w=1920, src_h=1080, frames=100, shots=[a, b])


def m(**over):
    data = {"trim": {"start": 102.0, "end": 108.0}, "style": {"template": "classic"}}
    data.update(over)
    return Montage.model_validate(data)


def test_plan_range_is_union_with_trim():
    assert plan_range(100, 110, None) == (100, 110)
    assert plan_range(100, 110, m(trim={"start": 95, "end": 108})) == (95, 110)


def test_slice_plan_keeps_frames_inside_trim():
    p = slice_plan(plan_100_110(), 102.0, 108.0)
    assert (p.start, p.end, p.frames) == (102.0, 108.0, 60)
    assert [(s.a, s.b) for s in p.shots] == [(0, 20), (20, 60)]
    assert len(p.shots[1].sx[0]) == 40 and len(p.shots[0].tops[0]) == 20
    assert covers(plan_100_110(), 102, 108) and not covers(plan_100_110(), 95, 108)


def test_apply_framing_overrides_only_inside_segment():
    p = apply_framing(slice_plan(plan_100_110(), 102.0, 108.0),
                      [FramingSegment(start=103.0, end=104.0, layout="FIT"), FramingSegment(start=105.0, end=106.0, x=0.9)])
    lay = [l for s in p.shots for l in s.layout]
    xs = [x for s in p.shots for x in s.x]
    assert lay[:10] == ["S0"] * 10 and lay[10:20] == ["FIT"] * 10 and lay[20] == "S0"
    assert xs[30:40] == [0.9] * 10 and xs[40] == 0.5


def test_stack_spans_from_plan():
    assert stack_spans(plan_100_110()) == [(104.0, 110.0)]


def test_words_edits_hidden_and_moved_out():
    words = [{"w": " a", "s": 101.0, "e": 101.5, "p": 1}, {"w": " bonjour", "s": 103.0, "e": 103.4, "p": 1},
             {"w": " toi", "s": 104.0, "e": 104.3, "p": 1}, {"w": " là", "s": 105.0, "e": 105.2, "p": 1}]
    mt = m(words={1: {"text": "Bonsoir"}, 2: {"hidden": True}, 3: {"start": 120.0, "end": 120.5}})
    out = effective_words(words, mt, 102.0, 108.0)
    assert [(w["w"], w["s"]) for w in out] == [(" Bonsoir", 103.0)]
    assert [w["w"] for w in effective_words(words, None, 102.0, 108.0)] == [" bonjour", " toi", " là"]


def test_template_overrides_merge_nested():
    tpl = effective_template({"size": 80, "title_bar": {"size": 72}}, m(style={"template": "classic",
                             "overrides": {"size": 96, "title_bar": {"margin_v": 300}}}))
    assert tpl.size == 96 and tpl.title_bar.size == 72 and tpl.title_bar.margin_v == 300


def test_title_text_and_switch():
    assert effective_title("Auto", None) == "Auto"
    assert effective_title("Auto", m(title={"text": "Mien"})) == "Mien"
    assert effective_title("Auto", m(title={"enabled": False})) is None
```

- [ ] **Étape 2 : lancer, vérifier l'échec**

Lancer : `docker compose run --rm -T test pytest -q tests/montage/test_apply.py`
Attendu : ÉCHEC (`ModuleNotFoundError: clipfactory.montage.apply`).

- [ ] **Étape 3 : implémenter**

```python
# clipfactory/montage/apply.py
"""Version effective d'un clip : l'automatique, plus les retouches du montage (spec éditeur §6)."""
from clipfactory.config import TemplateConfig
from clipfactory.montage.model import FramingSegment, Montage, deep_merge
from clipfactory.pipeline.analyze.plan import ClipPlan, ShotPlan
from clipfactory.pipeline.words import Word, words_between


def plan_range(clip_start: float, clip_end: float, montage: Montage | None) -> tuple[float, float]:
    """Plage à analyser : celle du clip, élargie aux bornes du montage."""
    if montage is None:
        return clip_start, clip_end
    return min(clip_start, montage.trim.start), max(clip_end, montage.trim.end)


def covers(plan: ClipPlan, start: float, end: float) -> bool:
    return plan.start <= start + 1e-3 and plan.end >= end - 1e-3


def _cut(values, lo: int, hi: int):
    return None if values is None else values[lo:hi]


def slice_plan(plan: ClipPlan, start: float, end: float) -> ClipPlan:
    """Sous-plan couvrant [start, end] (images réindexées à partir de 0)."""
    a0 = max(0, min(plan.frames, round((start - plan.start) * plan.fps)))
    a1 = max(a0, min(plan.frames, round((end - plan.start) * plan.fps)))
    shots = []
    for sh in plan.shots:
        lo, hi = max(sh.a, a0), min(sh.b, a1)
        if hi <= lo:
            continue
        i, j = lo - sh.a, hi - sh.a
        shots.append(ShotPlan(
            a=lo - a0, b=hi - a0, layout=sh.layout[i:j], x=sh.x[i:j], zoom=sh.zoom[i:j],
            sx=[v[i:j] for v in sh.sx] if sh.sx else None, sy=[v[i:j] for v in sh.sy] if sh.sy else None,
            size=sh.size, box=sh.box, fallback=sh.fallback,
            tops=[v[i:j] for v in sh.tops] if sh.tops else None))
    return plan.model_copy(update={"start": plan.start + a0 / plan.fps, "end": plan.start + a1 / plan.fps,
                                   "frames": a1 - a0, "shots": shots})


def apply_framing(plan: ClipPlan, segments: list[FramingSegment]) -> ClipPlan:
    """Chaque image dont l'instant tombe dans un segment prend son cadrage (champs absents : automatique)."""
    if not segments:
        return plan
    out = plan.model_copy(deep=True)
    for sh in out.shots:
        for k in range(sh.b - sh.a):
            t = out.start + (sh.a + k) / out.fps
            seg = next((s for s in segments if s.start - 1e-6 <= t < s.end - 1e-6), None)
            if seg is None:
                continue
            if seg.layout is not None and (seg.layout != "STACK" or sh.sx):
                sh.layout[k] = seg.layout
            if seg.x is not None:
                sh.x[k] = seg.x
            if seg.zoom is not None:
                sh.zoom[k] = seg.zoom
    return out


def stack_spans(plan: ClipPlan) -> list[tuple[float, float]]:
    """Intervalles (temps source) où l'écran partagé est possible : plans à deux personnes."""
    return [(round(plan.start + s.a / plan.fps, 3), round(plan.start + s.b / plan.fps, 3)) for s in plan.shots if s.sx]


def effective_words(all_words: list[Word], montage: Montage | None, start: float, end: float) -> list[Word]:
    words = list(all_words)
    if montage is not None:
        edited = []
        for i, w in enumerate(words):
            e = montage.words.get(i)
            if e is None:
                edited.append(w)
                continue
            if e.hidden:
                continue
            edited.append({**w, "w": f" {e.text.strip()}" if e.text else w["w"],
                           "s": e.start if e.start is not None else w["s"],
                           "e": e.end if e.end is not None else w["e"]})
        words = sorted(edited, key=lambda w: w["s"])
    return words_between(words, start, end)


def effective_template(base: dict, montage: Montage | None) -> TemplateConfig:
    return TemplateConfig.model_validate(deep_merge(base, montage.style.overrides) if montage else base)


def effective_title(auto_title: str, montage: Montage | None) -> str | None:
    if montage is None:
        return auto_title
    if montage.title.enabled is False:
        return None
    return montage.title.text if montage.title.text is not None else auto_title


def effective_keyword(auto_keyword: str | None, montage: Montage | None) -> str | None:
    return montage.hook_keyword if montage is not None and montage.hook_keyword else auto_keyword
```

Note : le titre désactivé par le montage passe à `None`, ce que `build_ass` et `title_band` traitent déjà comme « pas de titre ».

- [ ] **Étape 4 : lancer, vérifier le succès**

Lancer : `docker compose run --rm -T test pytest -q tests/montage`
Attendu : tous PASS.

- [ ] **Étape 5 : commit**

```bash
git add clipfactory/montage/apply.py tests/montage/test_apply.py
git commit -m "feat(montage): version effective du plan, des mots et du style"
```

---

### Tâche 4 : bandes dans l'ASS et `prepare()` partagé rendu/aperçu

**Fichiers :**
- Modifier : `clipfactory/pipeline/render/subtitles.py` (`build_ass` reçoit `bands`)
- Créer : `clipfactory/pipeline/render/prepare.py`
- Modifier : `clipfactory/pipeline/render/handler.py` (utilise `prepare`)
- Test : `tests/pipeline/render/test_bands.py`, `tests/pipeline/render/test_prepare.py`

**Interfaces :**
- Consomme : tâche 3 (toutes les fonctions `effective_*`, `slice_plan`, `apply_framing`, `covers`), `get_montage` (tâche 2), `Band` (tâche 1), `build_ass`, `plan_hook`, `HookTiming` (`subtitles.py`), `title_band`, `title_zone` (`band.py`), `load_framing`.
- Produit :
  - `build_ass(..., bands: list[Band] = ())` : chaque bande ajoute un style `Band<i>` et ses événements.
  - `class NeedsAnalysis(Exception)` (la plage du montage n'est pas couverte par `plan.json`).
  - `@dataclass RenderInputs: plan, words, tpl, template_name, title, keyword, band, first_cut, ass, hook, montage, face_frac`
  - `prepare(s, clip, template_name: str | None, montage: Montage | None) -> RenderInputs` (le nom du modèle vient du montage s'il existe, sinon de `template_name`, sinon du profil).

- [ ] **Étape 1 : écrire les tests qui échouent**

```python
# tests/pipeline/render/test_bands.py
from clipfactory.config import TemplateConfig
from clipfactory.montage.model import Band
from clipfactory.pipeline.render.subtitles import build_ass


def test_bands_become_styles_and_events():
    bands = [Band(text="LA QUESTION", start=12.0, end=14.0, y=1500, font="Montserrat ExtraBold", size=64,
                  color="#FFFFFF", background="#112233", padding=18, full_width=True),
             Band(text="petit", start=13.0, end=15.0, y=300, full_width=False, background="#000000")]
    ass = build_ass([], 10.0, 6.0, None, TemplateConfig(), [], bands=bands)
    assert "Style: Band0,Montserrat ExtraBold,64," in ass and "Style: Band1," in ass
    ev = [l for l in ass.splitlines() if ",Band0," in l]
    assert ev and ev[-1].startswith("Dialogue: 4,0:00:02.00,0:00:04.00,Band0") and ev[-1].endswith("LA QUESTION")
    # pleine largeur : un rectangle dessiné sur toute la largeur, couleur de fond en BGR ASS
    rect = [l for l in ass.splitlines() if "\\p1" in l]
    assert rect and "&H332211&" in rect[0] and "1080" in rect[0]


def test_band_text_cannot_inject_ass():
    b = Band(text="{\\p1}x", start=10.0, end=11.0, y=100)
    ass = build_ass([], 10.0, 2.0, None, TemplateConfig(), [], bands=[b])
    assert "{\\p1}x" not in ass
```

```python
# tests/pipeline/render/test_prepare.py
import json

import pytest

from clipfactory.db.models import Clip, Moment, Template
from clipfactory.montage.model import Montage
from clipfactory.pipeline.render.prepare import NeedsAnalysis, prepare
from clipfactory.storage import clip_dir, video_dir
from tests.pipeline.render.test_render import plan_for


def setup(session, video):
    words = [{"w": " salut", "s": 0.2, "e": 0.8, "p": 1}, {"w": " toi", "s": 1.0, "e": 1.4, "p": 1},
             {"w": " encore", "s": 2.0, "e": 2.6, "p": 1}]
    video_dir(video.id).mkdir(parents=True, exist_ok=True)
    (video_dir(video.id) / "transcript.json").write_text(json.dumps({"words": words}))
    m = Moment(video_id=video.id, start_s=0, end_s=3, score=8, hook="", reason="", title_idea="Titre auto",
               flags=[], selected=True, prompt_version="select/v1")
    clip = Clip(video_id=video.id, moment=m, start_s=0.0, end_s=3.0)
    session.add(clip)
    session.flush()
    path = clip_dir(video.id, clip.id) / "plan.json"
    path.parent.mkdir(parents=True)
    path.write_text(plan_for().model_dump_json())
    clip.plan_path = str(path)
    session.flush()
    return clip


def test_prepare_without_montage_matches_automatic(session, video, data_dir):
    clip = setup(session, video)
    inp = prepare(session, clip, None, None)
    assert inp.template_name == "classic" and inp.title == "Titre auto"
    assert [w["w"] for w in inp.words] == [" salut", " toi", " encore"] and "SALUT" in inp.ass


def test_prepare_applies_montage(session, video, data_dir):
    clip = setup(session, video)
    session.add(Template(name="minimal", config={"uppercase": False, "lowercase": True}))
    session.flush()
    mt = Montage.model_validate({"trim": {"start": 0.5, "end": 2.9}, "style": {"template": "minimal"},
                                 "words": {"2": {"text": "Bravo"}}, "title": {"enabled": False},
                                 "bands": [{"text": "Bande", "start": 1.0, "end": 2.0, "y": 1400}]})
    inp = prepare(session, clip, None, mt)
    assert inp.template_name == "minimal" and inp.title is None
    assert inp.plan.start == 0.5 and inp.plan.frames == 60
    assert [w["w"] for w in inp.words] == [" toi", " Bravo"] and "bravo" in inp.ass and "Bande" in inp.ass


def test_prepare_needs_analysis_when_trim_exceeds_plan(session, video, data_dir):
    clip = setup(session, video)
    mt = Montage.model_validate({"trim": {"start": 0.0, "end": 6.0}, "style": {"template": "classic"}})
    with pytest.raises(NeedsAnalysis):
        prepare(session, clip, None, mt)
```

- [ ] **Étape 2 : lancer, vérifier l'échec**

Lancer : `docker compose run --rm -T test pytest -q tests/pipeline/render/test_bands.py tests/pipeline/render/test_prepare.py`
Attendu : ÉCHEC (`build_ass() got an unexpected keyword argument 'bands'`, module `prepare` absent).

- [ ] **Étape 3 : implémenter les bandes dans `subtitles.py`**

Ajouter, avant `build_ass` :

```python
def _band_lines(band, i: int, t0: float, out_w: int) -> tuple[str, list[str]]:
    """Style et événements ASS d'une bande. Pleine largeur : rectangle dessiné (\\p1) sous le texte ;
    sinon boîte ajustée au texte (BorderStyle 3)."""
    from clipfactory.pipeline.render.fonts import text_width
    query = f"{band.font}:bold" if band.bold else band.font
    text = clean_title(band.text, False)
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if cur and text_width(trial, query, band.size) > out_w - 120:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    lines.append(cur)
    fg, bg = ass_color(band.color), ass_color(band.background)
    border = 1 if band.full_width else 3
    style = (f"Style: Band{i},{band.font},{band.size},{fg},{fg},&H00000000,{bg},{-1 if band.bold else 0},0,0,0,"
             f"100,100,0,0,{border},{0 if band.full_width else band.padding},0,8,60,60,0,1")
    start, end = ass_time(band.start - t0), ass_time(band.end - t0)
    events = []
    if band.full_width:
        h = len(lines) * band.size + 2 * band.padding
        events.append(f"Dialogue: 3,{start},{end},Band{i},,0,0,0,,"
                      f"{{\\an7\\pos(0,{band.y})\\p1\\bord0\\shad0\\1c{bg[:2]}{bg[4:]}&}}m 0 0 l {out_w} 0 {out_w} {h} 0 {h}")
    events.append(f"Dialogue: 4,{start},{end},Band{i},,0,0,{band.y + (band.padding if band.full_width else 0)},,"
                  + "\\N".join(lines))
    return style, events
```

Attention au format de couleur : `ass_color("#112233")` renvoie `&H00332211` ; la balise `\1c` attend `&H332211&`. Le code ci-dessus reconstruit `&H` + `332211` + `&` à partir de `bg` (`bg[:2]` = `&H`, `bg[4:]` = `332211`). Le test de l'étape 1 vérifie `&H332211&`.

Dans `build_ass`, ajouter le paramètre `bands: list = ()` (après `first_cut`) ; juste avant le `return`, ajouter :

```python
    band_styles = []
    for i, b in enumerate(bands):
        style, evs = _band_lines(b, i, t0, out_w)
        band_styles.append(style)
        events.extend(evs)
```

et insérer `*band_styles,` dans la liste des lignes, juste après la ligne `Style: Title,…`.

- [ ] **Étape 4 : implémenter `prepare.py`**

```python
# clipfactory/pipeline/render/prepare.py
"""Entrées du rendu d'un clip, montage compris : partagées par le worker et l'aperçu de l'éditeur, pour que
l'aperçu affiche exactement l'ASS du rendu final."""
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.config import TemplateConfig, load_framing
from clipfactory.db.models import Clip, Template
from clipfactory.errors import PermanentError
from clipfactory.montage.apply import (
    apply_framing, covers, effective_keyword, effective_template, effective_title, effective_words, slice_plan,
)
from clipfactory.montage.model import Montage
from clipfactory.pipeline.analyze.plan import ClipPlan
from clipfactory.pipeline.render.band import title_band
from clipfactory.pipeline.render.subtitles import HookTiming, build_ass, plan_hook
from clipfactory.pipeline.words import Word, load_transcript
from clipfactory.settings import get_settings
from clipfactory.storage import video_dir


class NeedsAnalysis(Exception):
    """Les bornes du montage sortent de la plage analysée : relancer analyze avant le rendu."""


@dataclass
class RenderInputs:
    plan: ClipPlan
    words: list[Word]
    tpl: TemplateConfig
    template_name: str
    title: str | None
    keyword: str | None
    band: int
    first_cut: float | None
    ass: str
    hook: HookTiming | None
    montage: Montage | None
    face_frac: float


def prepare(s: Session, clip: Clip, template_name: str | None, montage: Montage | None) -> RenderInputs:
    if not clip.plan_path:
        raise NeedsAnalysis("clip pas encore analysé")
    plan = ClipPlan.model_validate_json(Path(clip.plan_path).read_text(encoding="utf-8"))
    if montage is not None:
        if not covers(plan, montage.trim.start, montage.trim.end):
            raise NeedsAnalysis("bornes du montage hors de la plage analysée")
        plan = apply_framing(slice_plan(plan, montage.trim.start, montage.trim.end), montage.framing)
    name = montage.style.template if montage else (template_name or clip.video.profile.template.name)
    row = s.scalar(select(Template).where(Template.name == name))
    if row is None:
        raise PermanentError(f"modèle de style inconnu : {name}")
    tpl = effective_template(row.config, montage)
    all_words = load_transcript(video_dir(clip.video_id) / "transcript.json")["words"]
    words = effective_words(all_words, montage, plan.start, plan.end)
    title = effective_title(clip.moment.title_idea, montage)
    keyword = effective_keyword(clip.hook_keyword, montage)
    face_frac = load_framing(get_settings().config_dir).stack_face_frac
    band = title_band(plan, title, tpl, face_frac)
    first_cut = plan.shots[1].a / plan.fps if len(plan.shots) > 1 else None
    ass = build_ass(words, plan.start, plan.end - plan.start, title, tpl, plan.seams(), band=band,
                    hook_keyword=keyword, first_cut=first_cut, bands=montage.bands if montage else ())
    hook = plan_hook(words, plan.start, tpl, keyword, first_cut)
    return RenderInputs(plan, words, tpl, name, title, keyword, band, first_cut, ass, hook, montage, face_frac)
```

- [ ] **Étape 5 : brancher le handler de rendu sur `prepare` (sans montage pour l'instant)**

Dans `clipfactory/pipeline/render/handler.py`, remplacer le bloc qui va de `plan = ClipPlan…` jusqu'à `atomic_write_text(ass_path, …)` par :

```python
    inp = prepare(s, clip, name, None)
    plan, tpl, face_frac, band = inp.plan, inp.tpl, inp.face_frac, inp.band
    cdir = clip_dir(video.id, clip.id)
    ass_path = cdir / f"subs-{name}.ass"
    atomic_write_text(ass_path, inp.ass)
```

puis remplacer `hook = plan_hook(...)` par `hook = inp.hook` et `title_zone(clip.moment.title_idea, tpl, band)` par `title_zone(inp.title, tpl, band)`. Retirer les imports devenus inutiles (`ClipPlan`, `build_ass`, `plan_hook`, `load_transcript`, `words_between`, `TemplateConfig`, `load_framing`, `title_band`) et importer `prepare`.

- [ ] **Étape 6 : lancer les tests du rendu**

Lancer : `docker compose run --rm -T test pytest -q tests/pipeline/render`
Attendu : tous PASS (y compris les tests existants du handler de rendu).

- [ ] **Étape 7 : commit**

```bash
git add clipfactory/pipeline/render tests/pipeline/render/test_bands.py tests/pipeline/render/test_prepare.py
git commit -m "feat(render): bandes dans l'ASS et préparation partagée rendu/aperçu"
```

---

### Tâche 5 : calque B-roll

**Fichiers :**
- Créer : `clipfactory/pipeline/render/broll.py`
- Modifier : `clipfactory/pipeline/render/encode.py` (`render_clip(..., broll=())`)
- Test : `tests/pipeline/render/test_broll.py`

**Interfaces :**
- Consomme : `fit_box` (`frame.py`), `iter_frames`, `probe` (`clipfactory/media.py`).
- Produit : `class BrollLayer(path: Path, start: float, end: float, fit: str, offset: float, fps_str: str, out_w=1080, out_h=1920)` avec `frame_at(t: float) -> np.ndarray | None` (t relatif au début du clip, appels dans l'ordre croissant) et `close()` ; `render_clip(..., broll: Sequence[BrollLayer] = ())`.

- [ ] **Étape 1 : écrire les tests qui échouent**

```python
# tests/pipeline/render/test_broll.py
import cv2
import numpy as np

from clipfactory.media import iter_frames
from clipfactory.pipeline.render.broll import BrollLayer
from clipfactory.pipeline.render.encode import render_clip
from tests.helpers import make_test_video
from tests.pipeline.render.test_render import plan_for


def red_image(path, w=400, h=300):
    img = np.zeros((h, w, 3), np.uint8)
    img[:] = (0, 0, 255)
    cv2.imwrite(str(path), img)
    return path


def test_image_cover_fills_output_inside_interval(tmp_path):
    layer = BrollLayer(red_image(tmp_path / "r.png"), 1.0, 2.0, "cover", 0.0, "25/1")
    assert layer.frame_at(0.5) is None and layer.frame_at(2.0) is None
    f = layer.frame_at(1.5)
    assert f.shape == (1920, 1080, 3) and f[960, 540].tolist() == [0, 0, 255]


def test_image_contain_keeps_whole_image_on_blurred_background(tmp_path):
    f = BrollLayer(red_image(tmp_path / "r.png"), 0.0, 1.0, "contain", 0.0, "25/1").frame_at(0.1)
    assert f.shape == (1920, 1080, 3)
    assert f[960, 540].tolist() == [0, 0, 255]          # l'image entière au centre
    assert f[5, 5].tolist() != [0, 0, 255]              # fond flou et assombri autour


def test_video_broll_advances_with_offset(tmp_path):
    src = make_test_video(tmp_path / "b.mp4", seconds=3, size="320x240")
    layer = BrollLayer(src, 0.0, 2.0, "cover", 1.0, "25/1")
    frames = [layer.frame_at(i / 25) for i in range(50)]
    layer.close()
    assert all(f is not None and f.shape == (1920, 1080, 3) for f in frames)
    assert not np.array_equal(frames[0], frames[30])    # la vidéo avance


def test_render_clip_replaces_frames_with_broll(tmp_path):
    src = make_test_video(tmp_path / "src.mp4", seconds=3, size="640x360")
    ass = tmp_path / "subs.ass"
    ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n")
    layer = BrollLayer(red_image(tmp_path / "r.png"), 1.0, 2.0, "cover", 0.0, "25/1")
    render_clip(src, plan_for(), ass, tmp_path / "out.mp4", "x264", 0.28, broll=[layer])
    frames = list(iter_frames(tmp_path / "out.mp4", None, None, 108, 192))
    assert frames[37][96, 54, 2] > 200 and frames[37][96, 54, 0] < 60      # rouge pendant le B-roll
    assert not (frames[5][96, 54, 2] > 200 and frames[5][96, 54, 0] < 60)  # pas avant
```

- [ ] **Étape 2 : lancer, vérifier l'échec**

Lancer : `docker compose run --rm -T test pytest -q tests/pipeline/render/test_broll.py`
Attendu : ÉCHEC (module `broll` absent).

- [ ] **Étape 3 : implémenter**

```python
# clipfactory/pipeline/render/broll.py
"""Calque B-roll : une image ou une vidéo importée remplace l'image du clip sur son intervalle
(cover : plein écran recadré ; contain : image entière sur fond flou, comme les captures d'écran)."""
from pathlib import Path

import cv2
import numpy as np

from clipfactory.media import iter_frames, probe
from clipfactory.pipeline.render.frame import fit_box

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}


def cover(frame: np.ndarray, out_w: int, out_h: int) -> np.ndarray:
    h, w = frame.shape[:2]
    scale = max(out_w / w, out_h / h)
    big = cv2.resize(frame, (int(np.ceil(w * scale)), int(np.ceil(h * scale))), interpolation=cv2.INTER_AREA)
    y0, x0 = (big.shape[0] - out_h) // 2, (big.shape[1] - out_w) // 2
    return big[y0:y0 + out_h, x0:x0 + out_w]


class BrollLayer:
    def __init__(self, path: Path, start: float, end: float, fit: str, offset: float, fps_str: str,
                 out_w: int = 1080, out_h: int = 1920):
        self.start, self.end, self.fit, self.out_w, self.out_h = start, end, fit, out_w, out_h
        self._still: np.ndarray | None = None
        self._gen = None
        if path.suffix.lower() in IMAGE_EXT:
            img = cv2.imread(str(path), cv2.IMREAD_COLOR)
            if img is None:
                raise ValueError(f"image illisible : {path.name}")
            self._still = self._fit(img)
        else:
            info = probe(path)
            self._gen = iter_frames(path, offset, offset + (end - start) + 1.0, info.width, info.height, fps_str)
            self._last: np.ndarray | None = None
            self._index = -1
            num, den = (int(v) for v in fps_str.split("/"))
            self._fps = num / den

    def _fit(self, img: np.ndarray) -> np.ndarray:
        return cover(img, self.out_w, self.out_h) if self.fit == "cover" else fit_box(img, None, self.out_w, self.out_h)

    def frame_at(self, t: float) -> np.ndarray | None:
        if not self.start - 1e-6 <= t < self.end - 1e-6:
            return None
        if self._still is not None:
            return self._still
        want = int(round((t - self.start) * self._fps))
        while self._index < want:
            nxt = next(self._gen, None)
            if nxt is None:
                break  # vidéo plus courte que l'intervalle : on garde sa dernière image
            self._last, self._index = self._fit(nxt), self._index + 1
        return self._last

    def close(self) -> None:
        if self._gen is not None:
            self._gen.close()
```

Dans `encode.py` : ajouter le paramètre `broll: Sequence["BrollLayer"] = ()` à `render_clip` (importer `Sequence` depuis `collections.abc`), puis dans la boucle, juste après `out = compose(...)` :

```python
                t = i / plan.fps
                for layer in broll:
                    over = layer.frame_at(t)
                    if over is not None:
                        out = over
```

et dans le bloc `finally`, après `gen.close()` : `for layer in broll: layer.close()`.

- [ ] **Étape 4 : lancer, vérifier le succès**

Lancer : `docker compose run --rm -T test pytest -q tests/pipeline/render`
Attendu : tous PASS.

- [ ] **Étape 5 : commit**

```bash
git add clipfactory/pipeline/render/broll.py clipfactory/pipeline/render/encode.py tests/pipeline/render/test_broll.py
git commit -m "feat(render): calque B-roll image ou vidéo"
```

---

### Tâche 6 : graphe audio (musique avec baisse sous la voix, son du B-roll)

**Fichiers :**
- Créer : `clipfactory/pipeline/render/audio.py`
- Modifier : `clipfactory/pipeline/render/encode.py` (`render_clip(..., audio_layers=(), voice_volume=1.0)`)
- Test : `tests/pipeline/render/test_audio.py`

**Interfaces :**
- Produit : `@dataclass AudioLayer(path: Path, start: float, end: float, offset: float, volume: float, duck: bool)` (temps relatifs au clip) ; `audio_graph(dur: float, voice_volume: float, has_sfx: bool, layers: Sequence[AudioLayer]) -> tuple[list[str], str]` qui renvoie les arguments d'entrée supplémentaires (`["-i", chemin, …]`, dans l'ordre : effets puis calques) et le morceau de `filter_complex` produisant `[a]`, en supposant que l'entrée 0 est l'image (pipe) et l'entrée 1 la source.

- [ ] **Étape 1 : écrire les tests qui échouent**

```python
# tests/pipeline/render/test_audio.py
import subprocess

import numpy as np

from clipfactory.pipeline.render.audio import AudioLayer, audio_graph
from clipfactory.pipeline.render.encode import render_clip
from tests.helpers import make_test_video
from tests.pipeline.render.test_render import plan_for

SR = 48000


def tone(path, freq, seconds):
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={seconds}",
                    "-c:a", "libmp3lame", str(path)], check=True)
    return path


def band_level(audio, freq, a, b):
    seg = audio[int(a * SR):int(b * SR)]
    spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
    f = np.fft.rfftfreq(len(seg), 1 / SR)
    return float(spec[(f > freq - 30) & (f < freq + 30)].max())


def audio_of(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32)


def render_with(tmp_path, layers, voice_filter=None):
    src = make_test_video(tmp_path / "src.mp4", seconds=3, size="640x360", audio_filter=voice_filter)
    ass = tmp_path / "subs.ass"
    ass.write_text("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n")
    out = tmp_path / "out.mp4"
    render_clip(src, plan_for(), ass, out, "x264", 0.28, audio_layers=layers)
    return audio_of(out)


def test_graph_lists_inputs_in_order(tmp_path):
    a, b = tmp_path / "m.mp3", tmp_path / "b.mp4"
    inputs, graph = audio_graph(10.0, 1.0, True, [AudioLayer(a, 1, 5, 0, 0.3, True), AudioLayer(b, 2, 4, 1, 1.0, False)])
    assert inputs == ["-i", str(a), "-i", str(b)] and "sidechaincompress" in graph and graph.endswith("[a]")
    assert "[3:a]" in graph and "[4:a]" in graph       # 0 image, 1 voix, 2 effets, 3 et 4 calques


def test_music_is_ducked_under_the_voice(tmp_path):
    # voix (440 Hz) présente de 0 à 1,5 s puis silencieuse ; musique (1000 Hz) sur tout le clip
    music = tone(tmp_path / "m.mp3", 1000, 4)
    out = render_with(tmp_path, [AudioLayer(music, 0.0, 3.0, 0.0, 0.5, True)],
                      voice_filter="volume=enable='gte(t,1.5)':volume=0")
    during, after = band_level(out, 1000, 0.6, 1.3), band_level(out, 1000, 2.0, 2.7)
    assert after > during * 2       # la musique remonte d'au moins 6 dB quand la voix se tait


def test_short_music_leaves_silence_without_shifting(tmp_path):
    music = tone(tmp_path / "m.mp3", 1000, 1)        # 1 s de musique pour un intervalle de 2 s, départ à 0,5 s dedans
    out = render_with(tmp_path, [AudioLayer(music, 1.0, 3.0, 0.5, 0.8, False)])
    assert band_level(out, 1000, 1.05, 1.4) > 1.0    # musique présente au début de l'intervalle
    assert band_level(out, 1000, 0.2, 0.9) < band_level(out, 1000, 1.05, 1.4) / 20   # rien avant
    assert band_level(out, 1000, 1.7, 2.9) < band_level(out, 1000, 1.05, 1.4) / 20   # silence après la fin du fichier
    assert abs(len(out) / SR - 3.0) < 0.1
```

- [ ] **Étape 2 : lancer, vérifier l'échec**

Lancer : `docker compose run --rm -T test pytest -q tests/pipeline/render/test_audio.py`
Attendu : ÉCHEC (module `audio` absent).

- [ ] **Étape 3 : implémenter `audio.py`**

```python
# clipfactory/pipeline/render/audio.py
"""Graphe audio du rendu : voix normalisée, effets de l'accroche, musiques (baisse automatique sous la voix),
son du B-roll ; limiteur final. Entrée 0 : image (pipe) ; entrée 1 : source ; puis effets et calques."""
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path


@dataclass
class AudioLayer:
    path: Path
    start: float     # s, relatif au début du clip
    end: float
    offset: float    # départ dans le fichier
    volume: float
    duck: bool       # baisse automatique quand la voix parle (musique)


def audio_graph(dur: float, voice_volume: float, has_sfx: bool, layers: Sequence[AudioLayer]) -> tuple[list[str], str]:
    fades = f"afade=t=in:d=0.05,afade=t=out:st={max(dur - 0.15, 0):.2f}:d=0.15"
    inputs: list[str] = []
    parts: list[str] = []
    ducked = [i for i, layer in enumerate(layers) if layer.duck]
    voice = f"[1:a]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000,volume={voice_volume:g}"
    if ducked:
        voice += f",asplit={len(ducked) + 1}[voice]" + "".join(f"[key{i}]" for i in ducked)
    else:
        voice += "[voice]"
    parts.append(voice)
    mix = ["[voice]"]
    nxt = 2
    if has_sfx:
        parts.append(f"[{nxt}:a]aresample=48000[fx]")
        mix.append("[fx]")
        nxt += 1
    for i, layer in enumerate(layers):
        inputs += ["-i", str(layer.path)]
        length = layer.end - layer.start
        delay = int(round(layer.start * 1000))
        chain = (f"[{nxt}:a]atrim=start={layer.offset:.3f}:duration={length:.3f},asetpts=PTS-STARTPTS,"
                 f"aresample=48000,volume={layer.volume:g},adelay=delays={delay}:all=1,apad=whole_dur={dur:.3f}")
        if layer.duck:
            parts.append(chain + f"[raw{i}]")
            parts.append(f"[raw{i}][key{i}]sidechaincompress=threshold=0.02:ratio=8:attack=20:release=400[l{i}]")
        else:
            parts.append(chain + f"[l{i}]")
        mix.append(f"[l{i}]")
        nxt += 1
    if len(mix) == 1:
        parts.append(f"[voice]alimiter=limit=0.89,{fades}[a]")
    else:
        parts.append("".join(mix) + f"amix=inputs={len(mix)}:duration=first:normalize=0,alimiter=limit=0.89,{fades}[a]")
    return inputs, ";".join(parts)
```

- [ ] **Étape 4 : brancher dans `encode.py`**

Dans `render_clip`, ajouter les paramètres `audio_layers: Sequence["AudioLayer"] = ()` et `voice_volume: float = 1.0`, et remplacer tout le calcul actuel de `fades`/`audio` (branche avec et sans `sfx_path`) par :

```python
    extra_inputs, audio = audio_graph(dur, voice_volume, sfx_path is not None, audio_layers)
```

Dans la commande ffmpeg, remplacer `*(["-i", str(sfx_path)] if sfx_path is not None else []),` par :

```python
           *(["-i", str(sfx_path)] if sfx_path is not None else []), *extra_inputs,
```

(l'ordre des entrées doit rester : image, source, effets, calques — c'est celui qu'`audio_graph` suppose). Importer `AudioLayer, audio_graph` depuis `clipfactory.pipeline.render.audio`.

- [ ] **Étape 5 : lancer, vérifier le succès**

Lancer : `docker compose run --rm -T test pytest -q tests/pipeline/render`
Attendu : tous PASS (les tests existants des effets sonores, `test_sfx.py`, doivent rester verts).

- [ ] **Étape 6 : commit**

```bash
git add clipfactory/pipeline/render/audio.py clipfactory/pipeline/render/encode.py tests/pipeline/render/test_audio.py
git commit -m "feat(render): musique avec baisse sous la voix et son du B-roll"
```

---

### Tâche 7 : rendu d'un clip monté (analyse élargie, worker, contrôle informatif)

**Fichiers :**
- Modifier : `clipfactory/pipeline/render/handler.py`, `clipfactory/pipeline/analyze/handler.py`, `clipfactory/pipeline/graph.py`, `clipfactory/pipeline/qa.py`
- Test : `tests/pipeline/render/test_render_montage.py`, `tests/pipeline/test_graph.py` (ajout), `tests/pipeline/test_qa.py` (ajout)

**Interfaces :**
- Consomme : `prepare`, `NeedsAnalysis` (tâche 4), `BrollLayer` (tâche 5), `AudioLayer` (tâche 6), `get_montage` (tâche 2), `plan_range` (tâche 3).
- Produit :
  - `assets_dir(video_id: int, clip_id: int) -> Path` dans `clipfactory/storage.py` (`clip_dir(...) / "assets"`).
  - Le worker `render` applique toujours le montage du clip s'il en existe un ; s'il a besoin d'une analyse, il lève `PermanentError("bornes non analysées : relancer l'analyse")` (l'API enchaîne l'analyse avant, tâche 8).
  - `analyze` analyse `plan_range(clip.start_s, clip.end_s, montage)`.
  - `next_tasks` : `ANALYZE` → `RENDER` avec `payload = task.payload.get("render", {})`.
  - `qa` : pour un clip monté, bornes = `trim`, mots/modèle/titre effectifs ; `report["warnings"] = report["blocking"]`, `report["blocking"] = []`, état `to_review`.

- [ ] **Étape 1 : écrire les tests qui échouent**

```python
# tests/pipeline/render/test_render_montage.py
import cv2
import numpy as np
import pytest

from clipfactory.db.models import TaskKind
from clipfactory.errors import PermanentError
from clipfactory.media import iter_frames, probe
from clipfactory.montage.model import Montage
from clipfactory.montage.store import save_montage
from clipfactory.pipeline.render.handler import render
from clipfactory.queue import enqueue
from clipfactory.storage import assets_dir, clip_dir
from tests.pipeline.render.test_render import setup_clip


def save(session, clip, **data):
    base = {"trim": {"start": 0.5, "end": 2.5}, "style": {"template": "classic"}}
    base.update(data)
    save_montage(session, clip.id, Montage.model_validate(base), expected_version=0)


def test_render_applies_trim_broll_and_band(session, video, data_dir):
    clip = setup_clip(session, video, data_dir)
    folder = assets_dir(video.id, clip.id)
    folder.mkdir(parents=True)
    img = np.zeros((300, 400, 3), np.uint8)
    img[:] = (0, 0, 255)
    cv2.imwrite(str(folder / "rouge.png"), img)
    save(session, clip, broll=[{"asset": "rouge.png", "start": 1.0, "end": 1.5}],
         bands=[{"text": "Bande", "start": 0.5, "end": 2.5, "y": 1500}])
    render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id))
    out = clip_dir(video.id, clip.id) / "renders" / "classic.mp4"
    assert abs(probe(out).duration - 2.0) < 0.1                      # bornes du montage
    frames = list(iter_frames(out, None, None, 108, 192))
    assert frames[18][96, 54, 2] > 200 and frames[18][96, 54, 0] < 60  # B-roll rouge à 1,25 s (0,75 s du clip)
    assert "Bande" in (clip_dir(video.id, clip.id) / "subs-classic.ass").read_text()


def test_missing_asset_is_a_clear_permanent_error(session, video, data_dir):
    clip = setup_clip(session, video, data_dir)
    save(session, clip, music=[{"asset": "parti.mp3", "start": 0.5, "end": 2.0}])
    with pytest.raises(PermanentError, match="fichier importé introuvable"):
        render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id))


def test_trim_outside_analysis_is_permanent(session, video, data_dir):
    clip = setup_clip(session, video, data_dir)
    save(session, clip, trim={"start": 0.0, "end": 8.0})
    with pytest.raises(PermanentError, match="bornes non analysées"):
        render(session, enqueue(session, TaskKind.RENDER, clip_id=clip.id))
```

Dans `tests/pipeline/test_graph.py`, ajouter (en s'appuyant sur les fixtures et aides déjà présentes dans ce fichier) :

```python
def test_analyze_then_render_keeps_render_payload(session, video):
    from clipfactory.db.models import Task, TaskKind
    from clipfactory.pipeline.graph import next_tasks
    from clipfactory.queue import enqueue
    clip = make_clip(session, video)          # aide existante du fichier ; sinon reprendre celle de test_store.py
    t = enqueue(session, TaskKind.ANALYZE, clip_id=clip.id, payload={"render": {"chain": True, "montage": True}})
    next_tasks(session, t)
    r = session.query(Task).filter_by(kind="render").one()
    assert r.payload == {"chain": True, "montage": True}
```

(Vérifier le nom de l'aide qui crée un clip dans `tests/pipeline/test_graph.py` avec `grep -n "^def " tests/pipeline/test_graph.py` et l'utiliser.)

Dans `tests/pipeline/test_qa.py`, ajouter un test : avec un montage enregistré dont la coupe de début tombe en pleine voix (le cas existant qui produit `cut_start` bloquant), le clip reste `to_review`, `qa_report["blocking"] == []` et `"cut_start" in qa_report["warnings"]`. Partir du test existant qui vérifie le rejet sur coupe en pleine voix (`grep -n "cut_start" tests/pipeline/test_qa.py`), le dupliquer, et ajouter avant l'appel à `qa(...)` :

```python
    from clipfactory.montage.model import Montage
    from clipfactory.montage.store import save_montage
    save_montage(session, clip.id, Montage.model_validate(
        {"trim": {"start": clip.start_s, "end": clip.end_s}, "style": {"template": "classic"}}), expected_version=0)
```

et remplacer les assertions finales par :

```python
    assert clip.state == "to_review" and clip.qa_report["blocking"] == [] and "cut_start" in clip.qa_report["warnings"]
```

- [ ] **Étape 2 : lancer, vérifier l'échec**

Lancer : `docker compose run --rm -T test pytest -q tests/pipeline/render/test_render_montage.py tests/pipeline/test_graph.py tests/pipeline/test_qa.py`
Attendu : ÉCHEC (`assets_dir` absent ; montage ignoré par le rendu ; charge utile non transmise ; clip rejeté par le contrôle).

- [ ] **Étape 3 : implémenter**

`clipfactory/storage.py` :

```python
def assets_dir(video_id: int, clip_id: int) -> Path:
    """Fichiers importés dans l'éditeur (B-roll, musiques) pour ce clip."""
    return clip_dir(video_id, clip_id) / "assets"
```

`clipfactory/pipeline/render/handler.py` — après la vérification de la source et du nom de modèle :

```python
    montage, _ = get_montage(s, clip.id)
    try:
        inp = prepare(s, clip, name, montage)
    except NeedsAnalysis as e:
        raise PermanentError("bornes non analysées : relancer l'analyse") from e
    if montage is not None:
        name = inp.template_name
        tpl_row = s.scalar(select(Template).where(Template.name == name))
    layers, broll = [], []
    if montage is not None:
        folder = assets_dir(video.id, clip.id)
        for it in [*montage.broll, *montage.music]:
            if not (folder / it.asset).is_file():
                raise PermanentError(f"fichier importé introuvable : {it.asset}")
        t0 = inp.plan.start
        broll = [BrollLayer(folder / b.asset, b.start - t0, b.end - t0, b.fit, b.offset, inp.plan.fps_str)
                 for b in montage.broll]
        layers = [AudioLayer(folder / m.asset, m.start - t0, m.end - t0, m.offset, m.volume, True)
                  for m in montage.music]
        layers += [AudioLayer(folder / b.asset, b.start - t0, b.end - t0, b.offset, 1.0, False)
                   for b in montage.broll if b.sound]
```

puis passer `broll=broll, audio_layers=layers, voice_volume=montage.voice_volume if montage else 1.0` à `render_clip`. Le reste du handler (ASS, effets, écriture atomique, ligne `Render`) reste identique et utilise `inp`. Imports : `get_montage`, `NeedsAnalysis`, `BrollLayer`, `AudioLayer`, `assets_dir`.

`clipfactory/pipeline/analyze/handler.py` — remplacer la lecture des images et l'appel à `build_plan` pour utiliser la plage élargie :

```python
    montage, _ = get_montage(s, clip.id)
    start, end = plan_range(clip.start_s, clip.end_s, montage)
    frames = read_frames(video_dir(video.id) / "source.mp4", start, end, aw, ah, video.fps_str)
    ...
    plan = build_plan(frames, dets, detect_shots(frames), _ocr(), p, src_w=video.width, src_h=video.height,
                      fps=video.fps, fps_str=video.fps_str, start=start, end=end, speakers=speakers)
```

`clipfactory/pipeline/graph.py` — dans `next_tasks` :

```python
    elif kind is TaskKind.ANALYZE:
        enqueue(s, TaskKind.RENDER, clip_id=task.clip_id, payload=task.payload.get("render", {}))
```

`clipfactory/pipeline/qa.py` — au début de `qa()`, après `clip = …` :

```python
    montage, _ = get_montage(s, clip.id)
    start, end = (montage.trim.start, montage.trim.end) if montage else (clip.start_s, clip.end_s)
```

et utiliser `start`/`end` à la place de `clip.start_s`/`clip.end_s` pour `expected`, `cut_levels`, `first_ok` et `last_ok`. Pour un clip monté, prendre le modèle et le titre effectifs : remplacer `TemplateConfig(**tpl_row.config)` et `clip.moment.title_idea` dans l'appel à `overflowing_groups` par `inp.tpl` et `inp.title`, où `inp = prepare(s, clip, None, montage)` (sans montage, `prepare` renvoie le modèle du profil, comme aujourd'hui) ; le rendu contrôlé est celui de `inp.template_name`. Enfin, remplacer la dernière ligne par :

```python
    if montage is not None:  # clip monté : l'utilisateur a choisi ses bornes, on signale sans rejeter
        report["warnings"], report["blocking"] = report["blocking"], []
    clip.qa_score, clip.qa_report = score, report
    clip.state = ClipState.AUTO_REJECTED if report["blocking"] else ClipState.TO_REVIEW
```

- [ ] **Étape 4 : lancer toute la suite hors GPU**

Lancer : `docker compose run --rm -T test pytest -q -m "not gpu and not e2e"`
Attendu : tous PASS.

- [ ] **Étape 5 : commit**

```bash
git add clipfactory/storage.py clipfactory/pipeline tests/pipeline
git commit -m "feat(render): rendu d'un clip monté, analyse élargie et contrôle informatif"
```

---

### Tâche 8 : API de l'éditeur

**Fichiers :**
- Créer : `clipfactory/api/editor.py`
- Modifier : `clipfactory/api/app.py` (inclure le routeur ; retirer `_mount_editor` du prototype à la tâche 14 seulement)
- Test : `tests/api/test_editor_api.py`

**Interfaces :**
- Consomme : tout ce qui précède ; `probe` ; `font_file`, `ass_em_scale` (`render/fonts.py`) ; `enqueue`.
- Produit (préfixe aucun, routes listées dans la spec §7) :
  - `GET /clips/{id}/editor` → `{clip, video, plan, words, word_offset, templates, fonts, font_files, montage, version, assets, source_available, stack_spans}` ; `words` = transcription dans `[start − 30 − 1, end + 30 + 1]`, avec `word_offset` = index du premier mot renvoyé dans la transcription (les clés de `montage.words` sont des index absolus).
  - `GET /videos/{id}/source` (206 par plages).
  - `PUT /clips/{id}/montage` corps `{version: int, montage: Montage | null}` → `{version}` ; 409 / 422.
  - `POST /clips/{id}/montage/preview.ass` corps `Montage` → `text/plain` (ASS) ; 409 si la plage n'est pas analysée (message « l'aperçu sera disponible après l'analyse des nouvelles bornes »).
  - `PUT /clips/{id}/assets/{name}` corps brut → `{name, kind, duration}` ; 413 / 415.
  - `GET /clips/{id}/assets/{name}`, `GET /fonts?name=…`.
  - `POST /clips/{id}/montage/render` → `TaskOut` ; 409 si source absente ou aucun montage enregistré.
  - `GET /clips/{id}/montage/status?since={task_id}` → `{tasks: [{id, kind, state, error}], render_url, warnings, qa_score}`.

- [ ] **Étape 1 : écrire les tests qui échouent**

```python
# tests/api/test_editor_api.py
import json

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app, get_session
from clipfactory.db.models import Clip, Moment, Task
from clipfactory.storage import clip_dir, video_dir
from tests.helpers import make_test_video
from tests.pipeline.render.test_render import plan_for


@pytest.fixture
def client(sf, profile, data_dir):
    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def clip_id(sf, profile, data_dir):
    from clipfactory.db.models import Video
    with sf() as s:
        v = Video(url="https://x.y/v", profile_id=profile.id, state="done", width=640, height=360, fps=25.0,
                  fps_str="25/1", duration_s=3.0, title="Vidéo")
        s.add(v)
        s.flush()
        make_test_video(video_dir(v.id) / "source.mp4", seconds=3, size="640x360")
        words = [{"w": " salut", "s": 0.2, "e": 0.8, "p": 1}, {"w": " toi", "s": 1.0, "e": 1.4, "p": 1}]
        (video_dir(v.id) / "transcript.json").write_text(json.dumps({"words": words}))
        m = Moment(video_id=v.id, start_s=0, end_s=3, score=8, hook="", reason="", title_idea="Titre",
                   flags=[], selected=True, prompt_version="select/v1")
        c = Clip(video_id=v.id, moment=m, start_s=0.0, end_s=3.0, state="to_review")
        s.add(c)
        s.flush()
        p = clip_dir(v.id, c.id) / "plan.json"
        p.parent.mkdir(parents=True)
        p.write_text(plan_for().model_dump_json())
        c.plan_path = str(p)
        s.commit()
        return c.id


MONTAGE = {"trim": {"start": 0.0, "end": 3.0}, "style": {"template": "classic"}}


def test_editor_data(client, clip_id):
    d = client.get(f"/clips/{clip_id}/editor").json()
    assert d["clip"]["id"] == clip_id and d["version"] == 0 and d["montage"] is None
    assert d["source_available"] is True and d["word_offset"] == 0 and len(d["words"]) == 2
    assert d["fonts"] and all("scale" in f for f in d["fonts"]) and d["font_files"]


def test_save_conflict_and_validation(client, clip_id):
    r = client.put(f"/clips/{clip_id}/montage", json={"version": 0, "montage": MONTAGE})
    assert r.status_code == 200 and r.json()["version"] == 1
    assert client.put(f"/clips/{clip_id}/montage", json={"version": 0, "montage": MONTAGE}).status_code == 409
    bad = {**MONTAGE, "trim": {"start": 0.0, "end": 2.0}}   # moins de 5 s… mais la vidéo fait 3 s : refus
    r = client.put(f"/clips/{clip_id}/montage", json={"version": 1, "montage": bad})
    assert r.status_code == 422 and "5 et 180" in json.dumps(r.json(), ensure_ascii=False)


def test_preview_ass_equals_render_ass(client, clip_id, sf):
    from clipfactory.db.models import TaskKind
    from clipfactory.pipeline.render.handler import render
    from clipfactory.queue import enqueue
    mt = {**MONTAGE, "bands": [{"text": "Bande", "start": 1.0, "end": 2.0, "y": 1500}]}
    preview = client.post(f"/clips/{clip_id}/montage/preview.ass", json=mt).text
    client.put(f"/clips/{clip_id}/montage", json={"version": 0, "montage": mt})
    with sf() as s:
        clip = s.get(Clip, clip_id)
        render(s, enqueue(s, TaskKind.RENDER, clip_id=clip_id))
        written = (clip_dir(clip.video_id, clip_id) / "subs-classic.ass").read_text(encoding="utf-8")
    assert preview == written


def test_asset_upload_checks_type_and_size(client, clip_id, tmp_path):
    img = np.zeros((40, 40, 3), np.uint8)
    ok, png = cv2.imencode(".png", img)
    r = client.put(f"/clips/{clip_id}/assets/mon image.png", content=png.tobytes())
    assert r.status_code == 200 and r.json() == {"name": "mon_image.png", "kind": "image", "duration": None}
    assert client.put(f"/clips/{clip_id}/assets/faux.mp3", content=b"pas du son").status_code == 415
    assert client.get(f"/clips/{clip_id}/assets/mon_image.png").status_code == 200


def test_render_requires_source_and_montage(client, clip_id, sf):
    assert client.post(f"/clips/{clip_id}/montage/render").status_code == 409        # aucun montage
    client.put(f"/clips/{clip_id}/montage", json={"version": 0, "montage": MONTAGE})
    r = client.post(f"/clips/{clip_id}/montage/render")
    assert r.status_code == 202
    with sf() as s:
        assert [t.kind for t in s.query(Task).order_by(Task.id)] == ["render"]
        clip = s.get(Clip, clip_id)
        (video_dir(clip.video_id) / "source.mp4").unlink()
    assert client.get(f"/clips/{clip_id}/editor").json()["source_available"] is False
    assert client.post(f"/clips/{clip_id}/montage/render").status_code == 409


def test_render_with_wider_trim_chains_analysis(client, clip_id, sf):
    with sf() as s:
        v = s.get(Clip, clip_id).video
        v.duration_s = 60.0
        s.commit()
    wide = {**MONTAGE, "trim": {"start": 0.0, "end": 8.0}}
    client.put(f"/clips/{clip_id}/montage", json={"version": 0, "montage": wide})
    assert client.post(f"/clips/{clip_id}/montage/render").status_code == 202
    with sf() as s:
        t = s.query(Task).one()
        assert t.kind == "analyze" and t.payload == {"render": {"chain": True}}
    assert client.post(f"/clips/{clip_id}/montage/preview.ass", json=wide).status_code == 409
```

- [ ] **Étape 2 : lancer, vérifier l'échec**

Lancer : `docker compose run --rm -T test pytest -q tests/api/test_editor_api.py`
Attendu : ÉCHEC (routes absentes → 404/405).

- [ ] **Étape 3 : implémenter `clipfactory/api/editor.py`**

```python
"""Routes de l'éditeur de montage (spec éditeur §7)."""
import re
import tempfile
from pathlib import Path
from typing import Annotated

import cv2
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from clipfactory.db.models import Clip, Render, Task, TaskKind, Template
from clipfactory.media import probe
from clipfactory.montage.apply import covers, stack_spans
from clipfactory.montage.model import MAX_EXTEND_S, Montage, check_montage
from clipfactory.montage.store import VersionConflict, get_montage, save_montage, clear_montage
from clipfactory.pipeline.analyze.plan import ClipPlan
from clipfactory.pipeline.render.fonts import ass_em_scale, font_file
from clipfactory.pipeline.render.hook import font_query
from clipfactory.pipeline.render.prepare import NeedsAnalysis, prepare
from clipfactory.pipeline.words import load_transcript
from clipfactory.queue import enqueue
from clipfactory.storage import assets_dir, video_dir

SAFE = re.compile(r"[^A-Za-z0-9._-]+")
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
MAX_VISUAL, MAX_AUDIO = 200 * 1024 * 1024, 50 * 1024 * 1024
# Polices proposées dans l'éditeur : (nom affiché, nom ASS, gras)
EDITOR_FONTS = [("Montserrat Black", "Montserrat Black", False), ("Montserrat ExtraBold", "Montserrat ExtraBold", False),
                ("Montserrat Thin", "Montserrat Thin", False), ("Nimbus Sans (Helvetica)", "Nimbus Sans", True),
                ("URW Gothic", "URW Gothic", True), ("P052 (Palatino)", "P052", True),
                ("Nimbus Mono", "Nimbus Mono PS", True), ("Z003 (manuscrite)", "Z003", False),
                ("DejaVu Sans", "DejaVu Sans", True)]


def make_router(get_session) -> APIRouter:
    router = APIRouter()
    SessionDep = Annotated[Session, Depends(get_session)]

    def clip_or_404(s: Session, clip_id: int) -> Clip:
        clip = s.get(Clip, clip_id)
        if clip is None:
            raise HTTPException(404, "clip introuvable")
        return clip

    def source(clip: Clip) -> Path:
        return video_dir(clip.video_id) / "source.mp4"

    def font_specs(templates: dict[str, dict]) -> set[str]:
        specs = {f"{ass}:b" if bold else ass for _, ass, bold in EDITOR_FONTS}
        for cfg in templates.values():
            specs.add(f"{cfg.get('font', 'Montserrat Black')}:b" if cfg.get("bold") else cfg.get("font", "Montserrat Black"))
            specs.add((cfg.get("title_bar") or {}).get("font", "Montserrat ExtraBold"))
            specs.update((cfg.get("hook") or {}).get("glitch_fonts", []))
        return specs

    @router.get("/clips/{clip_id}/editor")
    def editor_data(clip_id: int, s: SessionDep) -> dict:
        clip = clip_or_404(s, clip_id)
        v = clip.video
        templates = {t.name: t.config for t in s.scalars(select(Template))}
        montage, version = get_montage(s, clip.id)
        plan = ClipPlan.model_validate_json(Path(clip.plan_path).read_text(encoding="utf-8")) if clip.plan_path else None
        all_words = load_transcript(video_dir(v.id) / "transcript.json")["words"]
        lo, hi = clip.start_s - MAX_EXTEND_S - 1, clip.end_s + MAX_EXTEND_S + 1
        idx = [i for i, w in enumerate(all_words) if lo <= w["s"] <= hi]
        folder = assets_dir(v.id, clip.id)
        return {
            "clip": {"id": clip.id, "start": clip.start_s, "end": clip.end_s, "title": clip.moment.title_idea,
                     "hook_keyword": clip.hook_keyword, "template": v.profile.template.name, "state": clip.state},
            "video": {"id": v.id, "width": v.width, "height": v.height, "fps": v.fps, "duration": v.duration_s,
                      "title": v.title},
            "plan": plan.model_dump() if plan else None,
            "stack_spans": stack_spans(plan) if plan else [],
            "words": [all_words[i] for i in idx], "word_offset": idx[0] if idx else 0,
            "templates": templates,
            "fonts": [{"label": label, "ass": ass, "bold": bold,
                       "scale": ass_em_scale(font_file(f"{ass}:bold" if bold else ass))} for label, ass, bold in EDITOR_FONTS],
            "font_files": sorted({f"/fonts?name={font_query(spec)}" for spec in font_specs(templates)}),
            "montage": montage.model_dump(mode="json") if montage else None, "version": version,
            "assets": sorted(p.name for p in folder.glob("*")) if folder.exists() else [],
            "source_available": source(clip).exists(),
        }

    @router.get("/videos/{video_id}/source")
    def video_source(video_id: int) -> FileResponse:
        path = video_dir(video_id) / "source.mp4"
        if not path.exists():
            raise HTTPException(404, "vidéo source supprimée")
        return FileResponse(path, media_type="video/mp4")

    class SaveIn(BaseModel):
        version: int
        montage: Montage | None

    def check(s: Session, clip: Clip, m: Montage) -> None:
        plan = ClipPlan.model_validate_json(Path(clip.plan_path).read_text(encoding="utf-8")) if clip.plan_path else None
        folder = assets_dir(clip.video_id, clip.id)
        errors = check_montage(
            m, clip_start=clip.start_s, clip_end=clip.end_s, source_duration=clip.video.duration_s or 0.0,
            stack_spans=stack_spans(plan) if plan else [],
            templates={t.name: t.config for t in s.scalars(select(Template))},
            assets={p.name for p in folder.glob("*")} if folder.exists() else set())
        if errors:
            raise HTTPException(422, errors)

    @router.put("/clips/{clip_id}/montage")
    def save(clip_id: int, body: SaveIn, s: SessionDep) -> dict:
        clip = clip_or_404(s, clip_id)
        if body.montage is not None:
            check(s, clip, body.montage)
        try:
            version = (save_montage(s, clip.id, body.montage, body.version) if body.montage is not None
                       else clear_montage(s, clip.id, body.version))
        except VersionConflict as e:
            raise HTTPException(409, str(e)) from e
        s.commit()
        return {"version": version}

    @router.post("/clips/{clip_id}/montage/preview.ass", response_class=PlainTextResponse)
    def preview(clip_id: int, montage: Montage, s: SessionDep) -> str:
        clip = clip_or_404(s, clip_id)
        try:
            return prepare(s, clip, None, montage).ass
        except NeedsAnalysis as e:
            raise HTTPException(409, "l'aperçu sera disponible après l'analyse des nouvelles bornes") from e

    @router.put("/clips/{clip_id}/assets/{name}")
    async def upload(clip_id: int, name: str, request: Request, s: SessionDep) -> dict:
        clip = clip_or_404(s, clip_id)
        safe = SAFE.sub("_", name).strip("._")[:120]
        ext = Path(safe).suffix.lower()
        if ext not in IMAGE_EXT | VIDEO_EXT | AUDIO_EXT:
            raise HTTPException(415, "type de fichier non pris en charge")
        data = await request.body()
        if len(data) > (MAX_AUDIO if ext in AUDIO_EXT else MAX_VISUAL):
            raise HTTPException(413, "fichier trop gros (200 Mo max pour le B-roll, 50 Mo pour la musique)")
        with tempfile.NamedTemporaryFile(suffix=ext) as tmp:
            tmp.write(data)
            tmp.flush()
            kind, duration = _identify(Path(tmp.name), ext)
            folder = assets_dir(clip.video_id, clip.id)
            folder.mkdir(parents=True, exist_ok=True)
            (folder / safe).write_bytes(data)
        return {"name": safe, "kind": kind, "duration": duration}

    @router.get("/clips/{clip_id}/assets/{name}")
    def get_asset(clip_id: int, name: str, s: SessionDep) -> FileResponse:
        clip = clip_or_404(s, clip_id)
        path = assets_dir(clip.video_id, clip.id) / SAFE.sub("_", name)
        if not path.is_file():
            raise HTTPException(404, "fichier importé introuvable")
        return FileResponse(path)

    @router.get("/fonts")
    def font(name: str) -> FileResponse:
        path = Path(font_file(name))
        if not str(path).startswith("/usr/share/fonts/") or not path.is_file():
            raise HTTPException(404, "police introuvable")
        return FileResponse(path)

    @router.post("/clips/{clip_id}/montage/render", status_code=202)
    def render_montage(clip_id: int, s: SessionDep) -> dict:
        clip = clip_or_404(s, clip_id)
        if not source(clip).exists():
            raise HTTPException(409, "vidéo source supprimée : rendu impossible")
        montage, _ = get_montage(s, clip.id)
        if montage is None:
            raise HTTPException(409, "aucun montage enregistré pour ce clip")
        plan = ClipPlan.model_validate_json(Path(clip.plan_path).read_text(encoding="utf-8")) if clip.plan_path else None
        if plan is None or not covers(plan, montage.trim.start, montage.trim.end):
            task = enqueue(s, TaskKind.ANALYZE, clip_id=clip.id, payload={"render": {"chain": True}})
        else:
            task = enqueue(s, TaskKind.RENDER, clip_id=clip.id, payload={"chain": True})
        s.commit()
        return {"id": task.id, "kind": task.kind, "state": task.state}

    @router.get("/clips/{clip_id}/montage/status")
    def status(clip_id: int, since: int, s: SessionDep) -> dict:
        clip = clip_or_404(s, clip_id)
        tasks = s.scalars(select(Task).where(Task.clip_id == clip.id, Task.id >= since).order_by(Task.id)).all()
        montage, _ = get_montage(s, clip.id)
        name = montage.style.template if montage else clip.video.profile.template.name
        row = s.scalar(select(Render).join(Template, Render.template_id == Template.id)
                       .where(Render.clip_id == clip.id, Template.name == name))
        done = tasks and all(t.state == "done" for t in tasks) and tasks[-1].kind == "qa"
        report = clip.qa_report or {}
        return {"tasks": [{"id": t.id, "kind": t.kind, "state": t.state, "error": t.error} for t in tasks],
                "render_url": f"/clips/{clip.id}/render?template={name}" if done and row else None,
                "warnings": report.get("warnings", []) if done else [], "qa_score": clip.qa_score if done else None}

    return router


def _identify(path: Path, ext: str) -> tuple[str, float | None]:
    """Vérifie que le fichier est bien ce que son extension annonce ; renvoie (genre, durée)."""
    if ext in IMAGE_EXT:
        if cv2.imread(str(path)) is None:
            raise HTTPException(415, "image illisible")
        return "image", None
    try:
        info = probe(path)
    except Exception as e:
        raise HTTPException(415, "fichier audio ou vidéo illisible") from e
    if ext in VIDEO_EXT and not info.width:
        raise HTTPException(415, "ce fichier ne contient pas de vidéo")
    return ("video" if ext in VIDEO_EXT else "audio"), info.duration
```

Avant d'écrire `_identify`, vérifier ce que renvoie `probe()` pour un fichier sans piste vidéo et pour un fichier illisible (`grep -n "def probe" -A25 clipfactory/media.py`) et adapter les deux tests (`info.width`, exception levée) à son comportement réel. Le test `faux.mp3` doit obtenir 415.

Dans `clipfactory/api/app.py`, après la définition de `get_session` :

```python
from clipfactory.api.editor import make_router  # noqa: E402

app.include_router(make_router(get_session))
```

(Le paramètre `get_session` permet aux tests de remplacer la session comme pour les autres routes.)

- [ ] **Étape 4 : lancer, vérifier le succès**

Lancer : `docker compose run --rm -T test pytest -q tests/api`
Attendu : tous PASS.

- [ ] **Étape 5 : commit**

```bash
git add clipfactory/api tests/api/test_editor_api.py
git commit -m "feat(api): routes de l'éditeur (montage, aperçu, imports, rendu, suivi)"
```

---

### Tâche 9 : application Next.js dans Docker

**Fichiers :**
- Créer : `docker/web.Dockerfile`, `web/` (généré par create-next-app puis ajusté), `web/next.config.ts`, `web/vitest.config.ts`, `web/src/lib/api.ts`, `web/src/lib/types.ts`, `web/src/app/clips/[id]/edit/page.tsx`, `web/src/components/Editor.tsx`
- Modifier : `compose.yaml` (service `web`), `.gitignore` (`web/node_modules`, `web/.next`)
- Test : `web/src/lib/api.test.ts`

**Interfaces :**
- Produit : `fetchEditor(clipId) -> Promise<EditorData>`, `saveMontage(clipId, version, montage) -> Promise<{version}>` (lève `ConflictError` sur 409, `ValidationError(messages: string[])` sur 422), `previewAss(clipId, montage) -> Promise<string | null>` (null sur 409), `uploadAsset(clipId, file) -> Promise<{name, kind, duration}>`, `startRender(clipId) -> Promise<{id}>`, `renderStatus(clipId, since) -> Promise<RenderStatus>` ; types `EditorData`, `Montage`, `Plan`, `Shot`, `Word`, `FontInfo`, `RenderStatus` dans `types.ts`. Toutes les requêtes passent par le préfixe `/backend` (réécrit vers l'API par Next.js).

- [ ] **Étape 1 : générer le projet dans Docker**

```bash
cd /home/elies/projets/clipping
docker run --rm -v "$PWD:/w" -w /w node:22-slim sh -c "npx --yes create-next-app@16 web --ts --app --eslint --src-dir --import-alias '@/*' --use-npm --no-tailwind --turbopack --yes"
docker run --rm -v "$PWD/web:/w" -w /w node:22-slim sh -c "npm i jassub@2.5 && npm i -D vitest@3 jsdom"
sudo chown -R "$(id -u):$(id -g)" web 2>/dev/null || docker run --rm -v "$PWD/web:/w" alpine chown -R "$(id -u):$(id -g)" /w
```

Vérifier : `ls web/src/app` contient `layout.tsx` et `page.tsx`.

- [ ] **Étape 2 : Dockerfile, service et configuration**

```dockerfile
# docker/web.Dockerfile
FROM node:22-slim
WORKDIR /app
COPY web/package.json web/package-lock.json ./
RUN npm ci
ENV NEXT_TELEMETRY_DISABLED=1
CMD ["npm", "run", "dev", "--", "--hostname", "0.0.0.0", "--port", "3000"]
```

Dans `compose.yaml`, ajouter :

```yaml
  web:
    build: { context: ., dockerfile: docker/web.Dockerfile }
    volumes:
      - ./web:/app
      - /app/node_modules
    environment:
      API_URL: http://api:8000
    ports: ["127.0.0.1:3000:3000"]
    depends_on: [api]
    restart: unless-stopped
```

```ts
// web/next.config.ts
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // l'éditeur appelle /backend/... ; Next.js relaie vers l'API FastAPI du réseau Docker (pas de CORS)
  async rewrites() {
    return [{ source: "/backend/:path*", destination: `${process.env.API_URL ?? "http://localhost:8000"}/:path*` }];
  },
  async headers() {
    // JASSUB utilise SharedArrayBuffer quand ces en-têtes sont présents (multi-thread)
    return [{ source: "/clips/:path*", headers: [
      { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
      { key: "Cross-Origin-Embedder-Policy", value: "require-corp" },
    ] }];
  },
};

export default nextConfig;
```

```ts
// web/vitest.config.ts
import { defineConfig } from "vitest/config";
import path from "node:path";

export default defineConfig({
  resolve: { alias: { "@": path.resolve(__dirname, "src") } },
  test: { environment: "jsdom", include: ["src/**/*.test.ts"] },
});
```

Dans `web/package.json`, ajouter le script `"test": "vitest run"`.

- [ ] **Étape 3 : écrire le test qui échoue**

```ts
// web/src/lib/api.test.ts
import { afterEach, describe, expect, it, vi } from "vitest";
import { ConflictError, ValidationError, previewAss, saveMontage } from "./api";

afterEach(() => vi.restoreAllMocks());

function reply(status: number, body: unknown) {
  return vi.spyOn(globalThis, "fetch").mockResolvedValue(
    new Response(typeof body === "string" ? body : JSON.stringify(body), { status }),
  );
}

describe("api", () => {
  it("renvoie la nouvelle version", async () => {
    reply(200, { version: 3 });
    await expect(saveMontage(7, 2, null)).resolves.toEqual({ version: 3 });
  });
  it("signale un conflit de version", async () => {
    reply(409, { detail: "version 2 périmée" });
    await expect(saveMontage(7, 2, null)).rejects.toBeInstanceOf(ConflictError);
  });
  it("remonte les messages de validation", async () => {
    reply(422, { detail: ["la durée du clip doit être entre 5 et 180 s"] });
    await expect(saveMontage(7, 2, null)).rejects.toMatchObject({ messages: ["la durée du clip doit être entre 5 et 180 s"] });
    expect(new ValidationError(["x"])).toBeInstanceOf(Error);
  });
  it("aperçu indisponible tant que les bornes ne sont pas analysées", async () => {
    reply(409, { detail: "…" });
    await expect(previewAss(7, {} as never)).resolves.toBeNull();
  });
});
```

Lancer : `docker compose build web && docker compose run --rm -T web npm test`
Attendu : ÉCHEC (module `./api` absent).

- [ ] **Étape 4 : implémenter les types et le client**

```ts
// web/src/lib/types.ts
export type Layout = "S0" | "S1" | "DUO" | "STACK" | "FIT";
export interface Shot { a: number; b: number; layout: Layout[]; x: number[]; zoom: number[];
  sx: number[][] | null; sy: number[][] | null; size: number[] | null; box: number[] | null; }
export interface Plan { start: number; end: number; fps: number; fps_str: string; src_w: number; src_h: number;
  frames: number; shots: Shot[]; }
export interface Word { w: string; s: number; e: number; p: number; }
export interface FontInfo { label: string; ass: string; bold: boolean; scale: number; }
export interface FramingSegment { start: number; end: number; layout?: Layout | null; x?: number | null; zoom?: number | null; }
export interface WordEdit { text?: string | null; start?: number | null; end?: number | null; hidden?: boolean; }
export interface Band { start: number; end: number; text: string; y: number; font: string; bold: boolean; size: number;
  color: string; background: string; padding: number; full_width: boolean; }
export interface Broll { start: number; end: number; asset: string; fit: "cover" | "contain"; sound: boolean; offset: number; }
export interface Music { start: number; end: number; asset: string; offset: number; volume: number; }
export interface Montage {
  trim: { start: number; end: number };
  framing: FramingSegment[];
  words: Record<string, WordEdit>;
  style: { template: string; overrides: Record<string, unknown> };
  title: { text?: string | null; enabled?: boolean | null };
  hook_keyword: string | null;
  bands: Band[]; broll: Broll[]; music: Music[];
  voice_volume: number;
}
export interface EditorData {
  clip: { id: number; start: number; end: number; title: string; hook_keyword: string | null; template: string; state: string };
  video: { id: number; width: number; height: number; fps: number; duration: number; title: string | null };
  plan: Plan | null; stack_spans: [number, number][];
  words: Word[]; word_offset: number;
  templates: Record<string, Record<string, unknown>>;
  fonts: FontInfo[]; font_files: string[];
  montage: Montage | null; version: number; assets: string[]; source_available: boolean;
}
export interface RenderStatus {
  tasks: { id: number; kind: string; state: string; error: string | null }[];
  render_url: string | null; warnings: string[]; qa_score: number | null;
}
```

```ts
// web/src/lib/api.ts
import type { EditorData, Montage, RenderStatus } from "./types";

export const BACKEND = "/backend";

export class ConflictError extends Error {}
export class ValidationError extends Error {
  constructor(public messages: string[]) { super(messages.join(" ; ")); }
}

async function detail(r: Response): Promise<string[]> {
  try {
    const body = await r.json();
    const d = body.detail;
    return Array.isArray(d) ? d.map((x) => (typeof x === "string" ? x : x.msg ?? JSON.stringify(x))) : [String(d)];
  } catch {
    return [`erreur ${r.status}`];
  }
}

export async function fetchEditor(clipId: number): Promise<EditorData> {
  const r = await fetch(`${BACKEND}/clips/${clipId}/editor`);
  if (!r.ok) throw new Error((await detail(r)).join(" ; "));
  return r.json();
}

export async function saveMontage(clipId: number, version: number, montage: Montage | null): Promise<{ version: number }> {
  const r = await fetch(`${BACKEND}/clips/${clipId}/montage`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ version, montage }),
  });
  if (r.status === 409) throw new ConflictError((await detail(r)).join(" ; "));
  if (r.status === 422) throw new ValidationError(await detail(r));
  if (!r.ok) throw new Error((await detail(r)).join(" ; "));
  return r.json();
}

export async function previewAss(clipId: number, montage: Montage): Promise<string | null> {
  const r = await fetch(`${BACKEND}/clips/${clipId}/montage/preview.ass`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(montage),
  });
  if (r.status === 409 || r.status === 422) return null;
  if (!r.ok) throw new Error((await detail(r)).join(" ; "));
  return r.text();
}

export async function uploadAsset(clipId: number, file: File): Promise<{ name: string; kind: string; duration: number | null }> {
  const r = await fetch(`${BACKEND}/clips/${clipId}/assets/${encodeURIComponent(file.name)}`, { method: "PUT", body: file });
  if (!r.ok) throw new Error((await detail(r)).join(" ; "));
  return r.json();
}

export async function startRender(clipId: number): Promise<{ id: number }> {
  const r = await fetch(`${BACKEND}/clips/${clipId}/montage/render`, { method: "POST" });
  if (!r.ok) throw new Error((await detail(r)).join(" ; "));
  return r.json();
}

export async function renderStatus(clipId: number, since: number): Promise<RenderStatus> {
  const r = await fetch(`${BACKEND}/clips/${clipId}/montage/status?since=${since}`);
  if (!r.ok) throw new Error((await detail(r)).join(" ; "));
  return r.json();
}
```

- [ ] **Étape 5 : page et composant d'entrée**

```tsx
// web/src/app/clips/[id]/edit/page.tsx
import Editor from "@/components/Editor";

export default async function EditPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <Editor clipId={Number(id)} />;
}
```

```tsx
// web/src/components/Editor.tsx
"use client";
import { useEffect, useState } from "react";
import { fetchEditor } from "@/lib/api";
import type { EditorData } from "@/lib/types";

export default function Editor({ clipId }: { clipId: number }) {
  const [data, setData] = useState<EditorData | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { fetchEditor(clipId).then(setData).catch((e) => setError(String(e.message ?? e))); }, [clipId]);
  if (error) return <main className="editor-error">Impossible d'ouvrir le clip : {error}</main>;
  if (!data) return <main className="editor-loading">Chargement du clip…</main>;
  return <main><h1>#{data.clip.id} — {data.clip.title}</h1></main>;
}
```

Remplacer `web/src/app/page.tsx` par un lien simple vers un clip à saisir (texte en français) et `layout.tsx` par `<html lang="fr">`.

- [ ] **Étape 6 : vérifier**

Lancer : `docker compose run --rm -T web npm test` → PASS. Puis `docker compose up -d web` et `curl -s http://127.0.0.1:3000/backend/clips/13/editor | head -c 200` → JSON du clip 13 (la réécriture vers l'API fonctionne). Ouvrir `http://localhost:3000/clips/13/edit` : le titre du clip s'affiche.

- [ ] **Étape 7 : commit**

```bash
git add docker/web.Dockerfile compose.yaml .gitignore web
git commit -m "feat(web): application Next.js de l'éditeur dans Docker"
```

---

### Tâche 10 : aperçu fidèle (cadrage sur canvas + sous-titres JASSUB)

**Fichiers :**
- Créer : `web/src/lib/framing.ts`, `web/src/components/Preview.tsx`, `tests/editor/__init__.py`, `tests/editor/test_framing_fixture.py`, `web/src/lib/__fixtures__/framing.json` (généré)
- Test : `web/src/lib/framing.test.ts`, `tests/editor/test_framing_fixture.py`

**Interfaces :**
- Consomme : `Plan`, `Shot`, `Montage`, `FramingSegment` (tâche 9) ; côté Python `single_rect`, `stack_rects` (`frame.py`), `apply_framing`, `slice_plan` (tâche 3).
- Produit :
  - `singleRect(w, h, cx, ch, outW, outH): [x, y, cw, ch]`, `stackRects(w, h, xs, ys, sizes, faceFrac, outW, outH): [x, y, pw, ph][]` (formules identiques à Python, entiers comme Python : troncature vers zéro de `int()`).
  - `frameAt(plan, srcTime): { layout, x, zoom, sx, sy, size, box, k }` qui applique les segments de cadrage du montage.
  - `clipStart(plan, trimStart): number` : début réel du clip rendu, calé sur une image comme `slice_plan` (arrondi de Python) ; c'est le zéro du fichier ASS.
  - Composant `<Preview data montage ass playing onTime />`.

- [ ] **Étape 1 : la fixture partagée Python → TypeScript (test qui échoue)**

```python
# tests/editor/test_framing_fixture.py
"""Garde l'aperçu de l'éditeur aligné sur le moteur : les mêmes entrées donnent les mêmes rectangles.
Régénérer la fixture : CF_UPDATE_FIXTURES=1 pytest tests/editor/test_framing_fixture.py"""
import json
import os
from pathlib import Path

from clipfactory.pipeline.render.frame import single_rect, stack_rects

FIXTURE = Path(__file__).resolve().parents[2] / "web/src/lib/__fixtures__/framing.json"
CASES = {
    "single": [[1920, 1080, cx, ch, 1080, 1920] for cx in (0.0, 0.31, 0.5, 0.97) for ch in (1080, 700)]
              + [[1080, 1920, 0.5, 1920, 1080, 1920], [1080, 1080, 0.5, 1080, 1080, 1708]],
    "stack": [[1920, 1080, [0.2, 0.8], [0.3, 0.35], [0.06, 0.1], 0.28, 1080, 1920],
              [1280, 720, [0.1, 0.95], [0.05, 0.9], [0.2, 0.02], 0.28, 1080, 1500]],
}


def build() -> dict:
    return {"single": [{"args": a, "rect": list(single_rect(*a))} for a in CASES["single"]],
            "stack": [{"args": a, "rects": [list(r) for r in stack_rects(*a)]} for a in CASES["stack"]]}


def test_fixture_up_to_date():
    expected = build()
    if os.environ.get("CF_UPDATE_FIXTURES"):
        FIXTURE.parent.mkdir(parents=True, exist_ok=True)
        FIXTURE.write_text(json.dumps(expected, indent=1))
    assert FIXTURE.exists() and json.loads(FIXTURE.read_text()) == expected, \
        "fixture périmée : CF_UPDATE_FIXTURES=1 pytest tests/editor/test_framing_fixture.py"
```

Lancer : `docker compose run --rm -T test pytest -q tests/editor` → ÉCHEC (fixture absente). Puis `docker compose run --rm -T -e CF_UPDATE_FIXTURES=1 test pytest -q tests/editor` → PASS et fichier créé.

- [ ] **Étape 2 : test TypeScript qui échoue**

```ts
// web/src/lib/framing.test.ts
import { describe, expect, it } from "vitest";
import fixture from "./__fixtures__/framing.json";
import { clipStart, frameAt, singleRect, stackRects } from "./framing";
import type { Montage, Plan } from "./types";

describe("formules du moteur", () => {
  it.each(fixture.single)("singleRect %#", ({ args, rect }) => {
    expect(singleRect(...(args as [number, number, number, number, number, number]))).toEqual(rect);
  });
  it.each(fixture.stack)("stackRects %#", ({ args, rects }) => {
    const [w, h, xs, ys, sizes, ff, ow, oh] = args as [number, number, number[], number[], number[], number, number, number];
    expect(stackRects(w, h, xs, ys, sizes, ff, ow, oh)).toEqual(rects);
  });
});

describe("clipStart", () => {
  it("cale le début sur une image comme slice_plan (arrondi au pair de Python)", () => {
    const plan = { start: 0, fps: 25 } as Plan;
    expect(clipStart(plan, 0.5)).toBeCloseTo(0.48);   // 12,5 images → 12 (arrondi au pair)
    expect(clipStart(plan, 0.54)).toBeCloseTo(0.56);  // 13,5 images → 14 (arrondi au pair)
  });
});

describe("frameAt", () => {
  const plan: Plan = { start: 100, end: 102, fps: 10, fps_str: "10/1", src_w: 1920, src_h: 1080, frames: 20, shots: [
    { a: 0, b: 20, layout: Array(20).fill("S0"), x: Array(20).fill(0.3), zoom: Array(20).fill(1080),
      sx: null, sy: null, size: null, box: null }] };
  const montage = { framing: [{ start: 101, end: 101.5, layout: "FIT", x: 0.9 }] } as unknown as Montage;
  it("applique le segment de cadrage", () => {
    expect(frameAt(plan, 100.5, montage).layout).toBe("S0");
    expect(frameAt(plan, 101.2, montage)).toMatchObject({ layout: "FIT", x: 0.9 });
    expect(frameAt(plan, 101.6, montage).x).toBe(0.3);
  });
});
```

Lancer : `docker compose run --rm -T web npm test` → ÉCHEC (module `./framing` absent). (Si l'import JSON est refusé, ajouter `"resolveJsonModule": true` dans `web/tsconfig.json`.)

- [ ] **Étape 3 : implémenter `framing.ts`**

```ts
// web/src/lib/framing.ts
// Formules de cadrage du moteur (clipfactory/pipeline/render/frame.py), à l'identique : la fixture
// partagée (__fixtures__/framing.json) vérifie qu'elles donnent les mêmes rectangles.
import type { Layout, Montage, Plan } from "./types";

const clamp = (v: number, lo: number, hi: number) => Math.trunc(Math.min(Math.max(v, lo), hi));
const pyRound = (v: number) => {   // round() de Python : arrondi au pair
  const f = Math.floor(v), d = v - f;
  return d > 0.5 || (d === 0.5 && f % 2 !== 0) ? f + 1 : f;
};

export function singleRect(w: number, h: number, cx: number, ch: number, outW: number, outH: number): number[] {
  ch = Math.trunc(Math.min(ch, h));
  let cw = Math.trunc(pyRound(ch * outW / outH));
  if (cw > w) { cw = w; ch = Math.trunc(pyRound(w * outH / outW)); }
  return [clamp(cx * w - cw / 2, 0, w - cw), 0, cw, ch];
}

export function stackRects(w: number, h: number, xs: number[], ys: number[], sizes: number[], faceFrac: number,
                           outW: number, outH: number): number[][] {
  const phOut = Math.floor(outH / 2);
  return xs.map((cx, j) => {
    let pw = Math.min(Math.max(sizes[j] * w / faceFrac, 0.28 * w), 0.625 * w);
    let ph = pw * phOut / outW;
    if (ph > h) { ph = h; pw = h * outW / phOut; }
    if (pw > w) { pw = w; ph = w * phOut / outW; }
    const pwi = Math.trunc(pw), phi = Math.trunc(ph);
    return [clamp(cx * w - pwi / 2, 0, w - pwi), clamp(ys[j] * h - 0.4 * phi, 0, h - phi), pwi, phi];
  });
}

export function clipStart(plan: Pick<Plan, "start" | "fps">, trimStart: number): number {
  // même calcul que slice_plan : premier indice d'image = round((trim.start - plan.start) * fps), arrondi au pair
  return plan.start + Math.max(0, pyRound((trimStart - plan.start) * plan.fps)) / plan.fps;
}

export interface FrameSpec { layout: Layout; x: number; zoom: number; sx: number[] | null; sy: number[] | null;
  size: number[] | null; box: number[] | null; }

export function frameAt(plan: Plan, srcTime: number, montage: Pick<Montage, "framing"> | null): FrameSpec {
  const i = Math.max(0, Math.min(plan.frames - 1, Math.round((srcTime - plan.start) * plan.fps)));
  let s = plan.shots.findIndex((sh) => i < sh.b);
  if (s < 0) s = plan.shots.length - 1;
  const sh = plan.shots[s], k = Math.min(Math.max(0, i - sh.a), sh.b - sh.a - 1);
  const spec: FrameSpec = { layout: sh.layout[k], x: sh.x[k], zoom: sh.zoom[k],
    sx: sh.sx ? sh.sx.map((v) => v[k]) : null, sy: sh.sy ? sh.sy.map((v) => v[k]) : null, size: sh.size, box: sh.box };
  const t = plan.start + i / plan.fps;
  const seg = montage?.framing.find((g) => g.start - 1e-6 <= t && t < g.end - 1e-6);
  if (seg) {
    if (seg.layout && (seg.layout !== "STACK" || spec.sx)) spec.layout = seg.layout;
    if (seg.x != null) spec.x = seg.x;
    if (seg.zoom != null) spec.zoom = seg.zoom;
  }
  return spec;
}
```

Lancer : `docker compose run --rm -T web npm test` → PASS. Si un cas de la fixture diffère, comparer pas à pas avec `frame.py` (arrondis `int()`/`round()`) ; ne pas modifier la fixture à la main.

- [ ] **Étape 4 : composant `Preview`**

```tsx
// web/src/components/Preview.tsx
"use client";
import { useEffect, useRef } from "react";
import JASSUB from "jassub";
import { BACKEND } from "@/lib/api";
import { clipStart, frameAt, singleRect, stackRects } from "@/lib/framing";
import type { EditorData, Montage } from "@/lib/types";

const OUT_W = 1080, OUT_H = 1920, FACE_FRAC = 0.28;

interface Props { data: EditorData; montage: Montage; ass: string | null; playing: boolean;
  time: number; onTime: (srcTime: number) => void; onEnded: () => void; }

export default function Preview({ data, montage, ass, playing, time, onTime, onEnded }: Props) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const subsRef = useRef<HTMLCanvasElement>(null);
  const jassub = useRef<JASSUB | null>(null);
  const media = useRef<Record<string, HTMLImageElement | HTMLVideoElement | HTMLAudioElement>>({});

  // sous-titres : une instance JASSUB en mode canvas, piste remplacée à chaque nouvel aperçu
  useEffect(() => {
    if (!subsRef.current) return;
    const inst = new JASSUB({ canvas: subsRef.current, subContent: ass ?? "[Script Info]\nScriptType: v4.00+\n",
      fonts: data.font_files.map((u) => `${BACKEND}${u}`) });
    jassub.current = inst;
    return () => { inst.destroy(); jassub.current = null; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data.clip.id]);
  useEffect(() => {
    const inst = jassub.current;
    if (inst && ass) inst.ready.then(() => inst.renderer.setTrack(ass));
  }, [ass]);

  // fichiers importés (B-roll, musiques)
  useEffect(() => {
    for (const it of [...montage.broll, ...montage.music]) {
      if (media.current[it.asset]) continue;
      const url = `${BACKEND}/clips/${data.clip.id}/assets/${encodeURIComponent(it.asset)}`;
      const lower = it.asset.toLowerCase();
      const el = /\.(png|jpe?g|webp)$/.test(lower) ? new Image()
        : /\.(mp4|mov|webm|mkv)$/.test(lower) ? Object.assign(document.createElement("video"), { playsInline: true })
        : new Audio();
      el.src = url;
      media.current[it.asset] = el;
    }
  }, [montage.broll, montage.music, data.clip.id]);

  // lecture et position
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    v.volume = Math.min(1, montage.voice_volume);
    if (playing) v.play().catch(() => {}); else v.pause();
  }, [playing, montage.voice_volume]);
  useEffect(() => {
    const v = videoRef.current;
    if (v && !playing && Math.abs(v.currentTime - time) > 0.02) v.currentTime = time;
  }, [time, playing]);

  // boucle de dessin
  useEffect(() => {
    let raf = 0;
    const draw = () => {
      const v = videoRef.current, c = canvasRef.current, plan = data.plan;
      if (v && c && plan && v.readyState >= 2) {
        const t = v.currentTime;
        if (playing && t >= montage.trim.end) { onEnded(); v.pause(); }
        if (playing) onTime(t);
        const ctx = c.getContext("2d")!;
        const w = data.video.width, h = data.video.height, f = frameAt(plan, t, montage);
        ctx.fillStyle = "#000"; ctx.fillRect(0, 0, OUT_W, OUT_H);
        if (f.layout === "FIT") {
          ctx.save(); ctx.filter = "blur(28px) brightness(0.85)";
          const sc = Math.max(OUT_W / w, OUT_H / h);
          ctx.drawImage(v, (OUT_W - w * sc) / 2, (OUT_H - h * sc) / 2, w * sc, h * sc); ctx.restore();
          const [bx, by, bw, bh] = f.box ?? [0, 0, 1, 1];
          const fs = Math.min(OUT_W / (bw * w), OUT_H * 0.6 / (bh * h));
          const dw = bw * w * fs, dh = bh * h * fs, top = Math.max(0, (OUT_H - dh) / 2 - 80);
          ctx.drawImage(v, bx * w, by * h, bw * w, bh * h, (OUT_W - dw) / 2, top, dw, dh);
        } else if (f.layout === "STACK" && f.sx && f.sy && f.size) {
          stackRects(w, h, f.sx, f.sy, f.size, FACE_FRAC, OUT_W, OUT_H)
            .forEach(([x, y, pw, ph], j) => ctx.drawImage(v, x, y, pw, ph, 0, j * OUT_H / 2, OUT_W, OUT_H / 2));
        } else {
          const [x, y, cw, ch] = singleRect(w, h, f.x, f.zoom, OUT_W, OUT_H);
          ctx.drawImage(v, x, y, cw, ch, 0, 0, OUT_W, OUT_H);
        }
        for (const b of montage.broll) {
          const el = media.current[b.asset] as HTMLImageElement | HTMLVideoElement | undefined;
          if (!el || t < b.start || t >= b.end) continue;
          const sw = "videoWidth" in el ? el.videoWidth : el.naturalWidth, sh = "videoHeight" in el ? el.videoHeight : el.naturalHeight;
          if (!sw) continue;
          if ("currentTime" in el && Math.abs(el.currentTime - (t - b.start + b.offset)) > 0.15) el.currentTime = t - b.start + b.offset;
          const sc = b.fit === "cover" ? Math.max(OUT_W / sw, OUT_H / sh) : Math.min(OUT_W / sw, OUT_H / sh);
          ctx.drawImage(el, (OUT_W - sw * sc) / 2, (OUT_H - sh * sc) / 2, sw * sc, sh * sc);
        }
        jassub.current?.manualRender({ expectedDisplayTime: performance.now(), width: OUT_W, height: OUT_H,
          mediaTime: t - clipStart(plan, montage.trim.start) });
      }
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [data, montage, playing, onTime, onEnded]);

  return (
    <div className="preview">
      <video ref={videoRef} src={`${BACKEND}/videos/${data.video.id}/source`} preload="auto" playsInline hidden crossOrigin="anonymous" />
      <canvas ref={canvasRef} width={OUT_W} height={OUT_H} className="preview-frame" />
      <canvas ref={subsRef} width={OUT_W} height={OUT_H} className="preview-subs" />
    </div>
  );
}
```

CSS (dans `web/src/app/globals.css`) : `.preview { position: relative; aspect-ratio: 9/16; height: 100%; }` et les deux canvas en `position: absolute; inset: 0; width: 100%; height: 100%;` (sous-titres par-dessus). La musique se synchronise de la même manière que le B-roll vidéo (éléments `<audio>` mis en lecture/pause avec la vidéo, `currentTime = t - start + offset`) ; ajouter cette synchronisation dans la boucle pour les éléments de `montage.music`, volume = `m.volume`.

Si le constructeur JASSUB ne trouve pas son worker sous Turbopack (erreur dans la console), copier `node_modules/jassub/dist/worker/worker.js` et `node_modules/jassub/dist/wasm/*` dans `web/public/jassub/` (script `postinstall`) et passer `workerUrl: "/jassub/worker.js"`, `wasmUrl: "/jassub/jassub-worker.wasm"`, `modernWasmUrl: "/jassub/jassub-worker-modern.wasm"`.

- [ ] **Étape 5 : vérifier dans un navigateur**

Brancher provisoirement `<Preview>` dans `Editor.tsx` avec `montage = data.montage ?? montage initial` (voir tâche 11 pour l'initialisation), `ass` obtenu par `previewAss`. Ouvrir `http://localhost:3000/clips/13/edit` : l'image recadrée et les sous-titres (cascade `minimal` comprise) s'affichent ; aucune erreur dans la console.

- [ ] **Étape 6 : commit**

```bash
git add web/src/lib/framing.ts web/src/lib/framing.test.ts web/src/lib/__fixtures__ web/src/components/Preview.tsx web/src/app/globals.css tests/editor
git commit -m "feat(web): aperçu fidèle, cadrage du moteur et sous-titres JASSUB"
```

---

### Tâche 11 : état du montage (annuler/rétablir, enregistrement automatique)

**Fichiers :**
- Créer : `web/src/lib/montage.ts`, `web/src/lib/useAutosave.ts`, `web/src/lib/usePreviewAss.ts`
- Test : `web/src/lib/montage.test.ts`

**Interfaces :**
- Consomme : types (tâche 9), `saveMontage`, `previewAss`, `ConflictError`, `ValidationError`.
- Produit :
  - `initialMontage(data: EditorData): Montage` (montage enregistré, sinon bornes du clip et modèle du clip, le reste vide).
  - `type Action` (union) et `reduce(m: Montage, a: Action): Montage` — actions : `setTrim`, `upsertSegment(index|null, seg)`, `removeSegment(index)`, `split(at: number, plan: Plan)`, `setWord(absIndex, edit | null)`, `setStyle(field, value)`, `resetStyle(field)`, `setTemplate(name)`, `setTitle(patch)`, `setKeyword(word|null)`, `add/update/remove` pour `bands`, `broll`, `music`, `setVoiceVolume(v)`.
  - `type History = { past: Montage[]; present: Montage; future: Montage[] }`, `historyReducer(h, a: Action | {type: "undo"} | {type: "redo"} | {type: "reset", montage})`.
  - `useAutosave(clipId, montage, version) -> { state: "idle" | "saving" | "saved" | "conflict" | "invalid" | "error", messages: string[], version }` (enregistre 2 s après la dernière modification).
  - `usePreviewAss(clipId, montage) -> string | null` (150 ms après la dernière modification).

- [ ] **Étape 1 : tests qui échouent**

```ts
// web/src/lib/montage.test.ts
import { describe, expect, it } from "vitest";
import { historyReducer, initialMontage, reduce } from "./montage";
import type { EditorData, Plan } from "./types";

const plan: Plan = { start: 100, end: 110, fps: 10, fps_str: "10/1", src_w: 1920, src_h: 1080, frames: 100, shots: [
  { a: 0, b: 40, layout: Array(40).fill("S0"), x: Array(40).fill(0.3), zoom: Array(40).fill(1080), sx: null, sy: null, size: null, box: null },
  { a: 40, b: 100, layout: Array(60).fill("S0"), x: Array(60).fill(0.5), zoom: Array(60).fill(1080), sx: null, sy: null, size: null, box: null }] };
const data = { clip: { id: 1, start: 100, end: 110, title: "T", hook_keyword: null, template: "classic", state: "to_review" },
  montage: null, plan } as unknown as EditorData;

describe("montage", () => {
  it("démarre sur les bornes et le modèle du clip", () => {
    const m = initialMontage(data);
    expect(m.trim).toEqual({ start: 100, end: 110 });
    expect(m.style).toEqual({ template: "classic", overrides: {} });
  });
  it("coupe à la tête de lecture : deux segments couvrant le plan", () => {
    const m = reduce(initialMontage(data), { type: "split", at: 102, plan });
    expect(m.framing).toEqual([{ start: 100, end: 102 }, { start: 102, end: 104 }]);
    const m2 = reduce(m, { type: "upsertSegment", index: 1, seg: { start: 102, end: 104, layout: "FIT" } });
    const m3 = reduce(m2, { type: "split", at: 103, plan });
    expect(m3.framing.map((s) => [s.start, s.end, s.layout ?? null])).toEqual([[100, 102, null], [102, 103, "FIT"], [103, 104, "FIT"]]);
  });
  it("réinitialise un réglage de style", () => {
    let m = reduce(initialMontage(data), { type: "setStyle", field: "size", value: 96 });
    expect(m.style.overrides).toEqual({ size: 96 });
    m = reduce(m, { type: "resetStyle", field: "size" });
    expect(m.style.overrides).toEqual({});
  });
  it("annule et rétablit", () => {
    let h = { past: [], present: initialMontage(data), future: [] };
    h = historyReducer(h, { type: "setKeyword", word: "amour" });
    h = historyReducer(h, { type: "undo" });
    expect(h.present.hook_keyword).toBeNull();
    h = historyReducer(h, { type: "redo" });
    expect(h.present.hook_keyword).toBe("amour");
  });
});
```

Lancer : `docker compose run --rm -T web npm test` → ÉCHEC (module absent).

- [ ] **Étape 2 : implémenter `montage.ts`**

```ts
// web/src/lib/montage.ts
import type { Band, Broll, EditorData, FramingSegment, Montage, Music, Plan, WordEdit } from "./types";

export function initialMontage(data: EditorData): Montage {
  return data.montage ?? {
    trim: { start: data.clip.start, end: data.clip.end }, framing: [], words: {},
    style: { template: data.clip.template, overrides: {} }, title: {}, hook_keyword: null,
    bands: [], broll: [], music: [], voice_volume: 1,
  };
}

type ListKey = "bands" | "broll" | "music";
type Item = { bands: Band; broll: Broll; music: Music };

export type Action =
  | { type: "setTrim"; start: number; end: number }
  | { type: "upsertSegment"; index: number | null; seg: FramingSegment }
  | { type: "removeSegment"; index: number }
  | { type: "split"; at: number; plan: Plan }
  | { type: "setWord"; index: number; edit: WordEdit | null }
  | { type: "setStyle"; field: string; value: unknown }
  | { type: "resetStyle"; field: string }
  | { type: "setTemplate"; name: string }
  | { type: "setTitle"; patch: Montage["title"] }
  | { type: "setKeyword"; word: string | null }
  | { type: "addItem"; key: ListKey; item: Item[ListKey] }
  | { type: "updateItem"; key: ListKey; index: number; patch: Partial<Item[ListKey]> }
  | { type: "removeItem"; key: ListKey; index: number }
  | { type: "setVoiceVolume"; value: number };

const sorted = (segs: FramingSegment[]) => [...segs].sort((a, b) => a.start - b.start);

function shotBounds(plan: Plan, t: number): [number, number] {
  const i = Math.round((t - plan.start) * plan.fps);
  const sh = plan.shots.find((s) => i >= s.a && i < s.b) ?? plan.shots[plan.shots.length - 1];
  return [plan.start + sh.a / plan.fps, plan.start + sh.b / plan.fps];
}

export function reduce(m: Montage, a: Action): Montage {
  switch (a.type) {
    case "setTrim": return { ...m, trim: { start: a.start, end: a.end } };
    case "upsertSegment": {
      const framing = [...m.framing];
      if (a.index === null) framing.push(a.seg); else framing[a.index] = a.seg;
      return { ...m, framing: sorted(framing) };
    }
    case "removeSegment": return { ...m, framing: m.framing.filter((_, i) => i !== a.index) };
    case "split": {
      const idx = m.framing.findIndex((s) => s.start < a.at && a.at < s.end);
      if (idx >= 0) {   // coupe un segment existant : les deux moitiés gardent ses réglages
        const s = m.framing[idx];
        const framing = [...m.framing];
        framing.splice(idx, 1, { ...s, end: a.at }, { ...s, start: a.at });
        return { ...m, framing: sorted(framing) };
      }
      const [lo, hi] = shotBounds(a.plan, a.at);   // sinon : le plan automatique sous la tête de lecture
      if (a.at <= lo || a.at >= hi) return m;
      return { ...m, framing: sorted([...m.framing, { start: lo, end: a.at }, { start: a.at, end: hi }]) };
    }
    case "setWord": {
      const words = { ...m.words };
      if (a.edit === null) delete words[String(a.index)]; else words[String(a.index)] = a.edit;
      return { ...m, words };
    }
    case "setStyle": return { ...m, style: { ...m.style, overrides: { ...m.style.overrides, [a.field]: a.value } } };
    case "resetStyle": {
      const overrides = { ...m.style.overrides };
      delete overrides[a.field];
      return { ...m, style: { ...m.style, overrides } };
    }
    case "setTemplate": return { ...m, style: { template: a.name, overrides: {} } };
    case "setTitle": return { ...m, title: { ...m.title, ...a.patch } };
    case "setKeyword": return { ...m, hook_keyword: a.word };
    case "addItem": return { ...m, [a.key]: [...m[a.key], a.item] };
    case "updateItem": return { ...m, [a.key]: m[a.key].map((it, i) => (i === a.index ? { ...it, ...a.patch } : it)) };
    case "removeItem": return { ...m, [a.key]: m[a.key].filter((_, i) => i !== a.index) };
    case "setVoiceVolume": return { ...m, voice_volume: a.value };
  }
}

export interface History { past: Montage[]; present: Montage; future: Montage[] }
export type HistoryAction = Action | { type: "undo" } | { type: "redo" } | { type: "reset"; montage: Montage };
const LIMIT = 200;

export function historyReducer(h: History, a: HistoryAction): History {
  if (a.type === "undo") return h.past.length ? { past: h.past.slice(0, -1), present: h.past[h.past.length - 1], future: [h.present, ...h.future] } : h;
  if (a.type === "redo") return h.future.length ? { past: [...h.past, h.present], present: h.future[0], future: h.future.slice(1) } : h;
  if (a.type === "reset") return { past: [], present: a.montage, future: [] };
  const next = reduce(h.present, a);
  return next === h.present ? h : { past: [...h.past, h.present].slice(-LIMIT), present: next, future: [] };
}
```

Note : le test « coupe » attend `[{start:100,end:102},{start:102,end:104}]` pour une coupe à 102 dans le premier plan (100–104) — c'est ce que produit la branche « plan automatique ».

- [ ] **Étape 3 : implémenter les deux hooks**

```ts
// web/src/lib/useAutosave.ts
"use client";
import { useEffect, useRef, useState } from "react";
import { ConflictError, ValidationError, saveMontage } from "./api";
import type { Montage } from "./types";

export type SaveState = "idle" | "saving" | "saved" | "conflict" | "invalid" | "error";

export function useAutosave(clipId: number, montage: Montage, initialVersion: number) {
  const [state, setState] = useState<SaveState>("idle");
  const [messages, setMessages] = useState<string[]>([]);
  const version = useRef(initialVersion);
  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }   // pas d'enregistrement à l'ouverture
    if (state === "conflict") return;
    const timer = setTimeout(async () => {
      setState("saving");
      try {
        version.current = (await saveMontage(clipId, version.current, montage)).version;
        setState("saved"); setMessages([]);
      } catch (e) {
        if (e instanceof ConflictError) setState("conflict");
        else if (e instanceof ValidationError) { setState("invalid"); setMessages(e.messages); }
        else { setState("error"); setMessages([String((e as Error).message)]); }
      }
    }, 2000);
    return () => clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [montage, clipId]);
  return { state, messages, version: version.current };
}
```

```ts
// web/src/lib/usePreviewAss.ts
"use client";
import { useEffect, useState } from "react";
import { previewAss } from "./api";
import type { Montage } from "./types";

export function usePreviewAss(clipId: number, montage: Montage): string | null {
  const [ass, setAss] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    const timer = setTimeout(() => previewAss(clipId, montage).then((a) => { if (alive) setAss(a); }).catch(() => {}), 150);
    return () => { alive = false; clearTimeout(timer); };
  }, [clipId, montage]);
  return ass;
}
```

- [ ] **Étape 4 : lancer les tests**

Lancer : `docker compose run --rm -T web npm test` → PASS.

- [ ] **Étape 5 : commit**

```bash
git add web/src/lib/montage.ts web/src/lib/montage.test.ts web/src/lib/useAutosave.ts web/src/lib/usePreviewAss.ts
git commit -m "feat(web): état du montage, annuler/rétablir et enregistrement automatique"
```

---

### Tâche 12 : timeline

**Fichiers :**
- Créer : `web/src/lib/timeline.ts`, `web/src/components/Timeline.tsx`
- Test : `web/src/lib/timeline.test.ts`

**Interfaces :**
- Consomme : `Montage`, `Plan`, `Word`, `Action` (tâche 11).
- Produit :
  - `type TrackItem = { track: "clip" | "framing" | "words" | "bands" | "broll" | "music"; id: string; start: number; end: number; label: string; resizable: boolean; kind?: string; edited?: boolean }`
  - `buildItems(data: EditorData, m: Montage): TrackItem[]` (plans automatiques + segments du montage sur la piste Cadrage ; mots avec index absolu `word_offset + i` ; masqués marqués `kind: "hidden"`).
  - `viewRange(data, m): [number, number]` (bornes ± 30 s, limitées à la vidéo).
  - `toPx(t, view, pxPerSec)`, `toTime(px, view, pxPerSec)`.
  - `dragResult(item, mode: "move" | "start" | "end", dt, view): { start: number; end: number }` (ne sort jamais de `view`, durée ≥ 0,05 s).
  - Composant `<Timeline data montage time onSeek dispatch selected onSelect />`.

- [ ] **Étape 1 : tests qui échouent**

```ts
// web/src/lib/timeline.test.ts
import { describe, expect, it } from "vitest";
import { buildItems, dragResult, viewRange } from "./timeline";
import type { EditorData, Montage } from "./types";

const data = {
  clip: { id: 1, start: 100, end: 110, title: "T", hook_keyword: null, template: "classic", state: "to_review" },
  video: { id: 1, width: 1920, height: 1080, fps: 10, duration: 120, title: null },
  plan: { start: 100, end: 110, fps: 10, fps_str: "10/1", src_w: 1920, src_h: 1080, frames: 100, shots: [
    { a: 0, b: 100, layout: Array(100).fill("S0"), x: Array(100).fill(0.5), zoom: Array(100).fill(1080), sx: null, sy: null, size: null, box: null }] },
  words: [{ w: " a", s: 101, e: 101.3, p: 1 }, { w: " b", s: 102, e: 102.4, p: 1 }], word_offset: 40,
} as unknown as EditorData;
const m = { trim: { start: 100, end: 110 }, framing: [{ start: 103, end: 104, layout: "FIT" }],
  words: { "41": { hidden: true } }, bands: [], broll: [], music: [] } as unknown as Montage;

describe("timeline", () => {
  it("vue limitée à la vidéo, ± 30 s autour du clip", () => {
    expect(viewRange(data, m)).toEqual([70, 120]);
  });
  it("éléments : clip, plan auto, segment retouché, mots avec index absolu", () => {
    const items = buildItems(data, m);
    expect(items.find((i) => i.track === "clip")).toMatchObject({ start: 100, end: 110 });
    expect(items.filter((i) => i.track === "framing").map((i) => i.edited ?? false)).toEqual([false, true]);
    expect(items.filter((i) => i.track === "words").map((i) => [i.id, i.kind ?? null])).toEqual([["40", null], ["41", "hidden"]]);
  });
  it("glisser ne sort pas de la vue et garde une durée minimale", () => {
    const item = { track: "bands", id: "0", start: 105, end: 107, label: "", resizable: true } as const;
    expect(dragResult(item, "move", -100, [70, 120])).toEqual({ start: 70, end: 72 });
    expect(dragResult(item, "end", -5, [70, 120])).toEqual({ start: 105, end: 105.05 });
  });
});
```

Lancer : `docker compose run --rm -T web npm test` → ÉCHEC.

- [ ] **Étape 2 : implémenter `timeline.ts`**

```ts
// web/src/lib/timeline.ts
import type { EditorData, Montage } from "./types";

export type Track = "clip" | "framing" | "words" | "bands" | "broll" | "music";
export interface TrackItem { track: Track; id: string; start: number; end: number; label: string;
  resizable: boolean; kind?: string; edited?: boolean; }
export const TRACKS: [Track, string][] = [["clip", "Clip"], ["framing", "Cadrage"], ["words", "Sous-titres"],
  ["bands", "Bandes"], ["broll", "B-roll"], ["music", "Musique"]];
const LAYOUT_LABEL: Record<string, string> = { S0: "1 personne", S1: "1 personne", DUO: "2 personnes",
  STACK: "écran partagé", FIT: "image entière" };

export function viewRange(data: EditorData, m: Montage): [number, number] {
  return [Math.max(0, Math.min(data.clip.start, m.trim.start) - 30), Math.min(data.video.duration, Math.max(data.clip.end, m.trim.end) + 30)];
}

export const toPx = (t: number, view: [number, number], pxPerSec: number) => (t - view[0]) * pxPerSec;
export const toTime = (px: number, view: [number, number], pxPerSec: number) => view[0] + px / pxPerSec;

export function buildItems(data: EditorData, m: Montage): TrackItem[] {
  const items: TrackItem[] = [{ track: "clip", id: "clip", start: m.trim.start, end: m.trim.end, label: "Clip", resizable: true }];
  const plan = data.plan;
  if (plan) plan.shots.forEach((sh, i) => {
    const kinds = [...new Set(sh.layout)];
    items.push({ track: "framing", id: `auto-${i}`, start: plan.start + sh.a / plan.fps, end: plan.start + sh.b / plan.fps,
      label: kinds.length === 1 ? LAYOUT_LABEL[kinds[0]] : "mixte", resizable: false, kind: "auto" });
  });
  m.framing.forEach((s, i) => items.push({ track: "framing", id: `seg-${i}`, start: s.start, end: s.end,
    label: `${s.layout ? LAYOUT_LABEL[s.layout] : "automatique"} ✎`, resizable: true, edited: true }));
  data.words.forEach((w, i) => {
    const index = data.word_offset + i, e = m.words[String(index)] ?? {};
    items.push({ track: "words", id: String(index), start: e.start ?? w.s, end: e.end ?? w.e, label: (e.text ?? w.w).trim(),
      resizable: true, kind: e.hidden ? "hidden" : undefined, edited: Object.keys(e).length > 0 || undefined });
  });
  for (const key of ["bands", "broll", "music"] as const)
    m[key].forEach((it, i) => items.push({ track: key, id: String(i), start: it.start, end: it.end,
      label: "text" in it ? it.text : it.asset, resizable: true }));
  return items;
}

export function dragResult(item: Pick<TrackItem, "start" | "end">, mode: "move" | "start" | "end", dt: number,
                           view: [number, number]): { start: number; end: number } {
  const len = item.end - item.start;
  if (mode === "move") {
    const start = Math.min(Math.max(item.start + dt, view[0]), view[1] - len);
    return { start: +start.toFixed(3), end: +(start + len).toFixed(3) };
  }
  if (mode === "start") return { start: +Math.min(Math.max(item.start + dt, view[0]), item.end - 0.05).toFixed(3), end: item.end };
  return { start: item.start, end: +Math.max(Math.min(item.end + dt, view[1]), item.start + 0.05).toFixed(3) };
}
```

Note : dans le test, les plans automatiques passent en premier sur la piste Cadrage (`edited` absent → `false` dans le test via `?? false`), puis les segments du montage (`edited: true`).

- [ ] **Étape 3 : composant `Timeline`**

Composant client qui :
- affiche une règle graduée en secondes du clip (0 = `trim.start`), un pas de 1, 2 ou 5 s selon le zoom, et les pistes de `TRACKS` ;
- assombrit les zones hors de `trim` ;
- positionne chaque `TrackItem` avec `toPx` (largeur = `(end - start) * pxPerSec`, minimum 4 px), avec des poignées gauche/droite si `resizable` ;
- au `pointerdown` sur la règle : `onSeek(toTime(...))`, et suivi au glisser ;
- au `pointerdown` sur un élément : `onSelect({ track, id })`, puis au `pointermove` calcule `dragResult(item, mode, dx / pxPerSec, view)` et envoie l'action correspondante (`setTrim`, `upsertSegment` pour un segment `seg-i`, `setWord` avec `start`/`end` pour un mot, `updateItem` pour bandes/B-roll/musique) ; les plans `auto-*` ne se déplacent pas (clic = sélection et positionnement de la tête de lecture) ;
- fait défiler la vue pour garder la tête de lecture visible pendant la lecture ;
- expose un curseur de zoom (20 à 400 px/s).

Écrire le composant avec des `div` positionnés en absolu (comme le prototype `clipfactory/editor/static/editor.js`, fonctions `renderTimeline` et les gestionnaires `mousedown`/`mousemove`, à reprendre en React avec `useState` pour le zoom et `useRef` pour le glisser en cours). Les libellés des pistes et les infobulles sont en français.

- [ ] **Étape 4 : lancer les tests**

Lancer : `docker compose run --rm -T web npm test` → PASS.

- [ ] **Étape 5 : commit**

```bash
git add web/src/lib/timeline.ts web/src/lib/timeline.test.ts web/src/components/Timeline.tsx
git commit -m "feat(web): timeline à pistes (bornes, cadrage, mots, bandes, B-roll, musique)"
```

---

### Tâche 13 : panneaux, import, rendu et assemblage de l'éditeur

**Fichiers :**
- Créer : `web/src/components/Inspector.tsx`, `web/src/components/StylePanel.tsx`, `web/src/components/AddPanel.tsx`, `web/src/components/RenderBar.tsx`, `web/src/lib/useRender.ts`, `web/src/app/editor.css`
- Modifier : `web/src/components/Editor.tsx`
- Test : `web/src/lib/useRender.test.ts`

**Interfaces :**
- Consomme : tout ce qui précède.
- Produit :
  - `nextRenderStep(status: RenderStatus): { label: string; done: boolean; failed: string | null }` (pur, testé) : « Analyse des nouvelles bornes… », « Rendu… », « Contrôle… », « Terminé », ou l'erreur de la tâche en échec.
  - `useRender(clipId)` → `{ start(): Promise<void>, step, status }` (interroge `renderStatus` toutes les 1,5 s jusqu'à « terminé » ou échec).
  - L'éditeur complet : aperçu, transport (lecture/pause, début, temps), timeline, onglets Sélection / Style / Ajouter, barre d'enregistrement (état de `useAutosave`), barre de rendu.

- [ ] **Étape 1 : test qui échoue**

```ts
// web/src/lib/useRender.test.ts
import { describe, expect, it } from "vitest";
import { nextRenderStep } from "./useRender";

const st = (tasks: [string, string, string | null][], url: string | null = null) =>
  ({ tasks: tasks.map(([kind, state, error], id) => ({ id, kind, state, error })), render_url: url, warnings: [], qa_score: null });

describe("étapes du rendu", () => {
  it("affiche l'étape en cours", () => {
    expect(nextRenderStep(st([["analyze", "running", null]])).label).toBe("Analyse des nouvelles bornes…");
    expect(nextRenderStep(st([["analyze", "done", null], ["render", "running", null]])).label).toBe("Rendu…");
    expect(nextRenderStep(st([["render", "done", null], ["qa", "pending", null]])).label).toBe("Contrôle…");
  });
  it("termine avec le lien du rendu", () => {
    expect(nextRenderStep(st([["render", "done", null], ["qa", "done", null]], "/clips/1/render?template=classic")))
      .toEqual({ label: "Terminé", done: true, failed: null });
  });
  it("remonte l'erreur", () => {
    expect(nextRenderStep(st([["render", "failed", "fichier importé introuvable : a.mp3"]])).failed)
      .toBe("fichier importé introuvable : a.mp3");
  });
});
```

Lancer : `docker compose run --rm -T web npm test` → ÉCHEC.

- [ ] **Étape 2 : implémenter `useRender.ts`**

```ts
// web/src/lib/useRender.ts
"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { renderStatus, startRender } from "./api";
import type { RenderStatus } from "./types";

const LABEL: Record<string, string> = { analyze: "Analyse des nouvelles bornes…", render: "Rendu…", qa: "Contrôle…" };

export function nextRenderStep(s: RenderStatus): { label: string; done: boolean; failed: string | null } {
  const failed = s.tasks.find((t) => t.state === "failed");
  if (failed) return { label: "Échec", done: true, failed: failed.error ?? "erreur inconnue" };
  if (s.render_url) return { label: "Terminé", done: true, failed: null };
  const current = s.tasks.find((t) => t.state !== "done") ?? s.tasks[s.tasks.length - 1];
  return { label: current ? LABEL[current.kind] ?? "En attente…" : "En attente…", done: false, failed: null };
}

export function useRender(clipId: number) {
  const [status, setStatus] = useState<RenderStatus | null>(null);
  const since = useRef<number | null>(null);
  const start = useCallback(async () => {
    const t = await startRender(clipId);
    since.current = t.id;
    setStatus({ tasks: [{ id: t.id, kind: "render", state: "pending", error: null }], render_url: null, warnings: [], qa_score: null });
  }, [clipId]);
  useEffect(() => {
    if (since.current === null || !status || nextRenderStep(status).done) return;
    const timer = setTimeout(async () => setStatus(await renderStatus(clipId, since.current!)), 1500);
    return () => clearTimeout(timer);
  }, [status, clipId]);
  return { start, status, step: status ? nextRenderStep(status) : null };
}
```

- [ ] **Étape 3 : panneaux et assemblage**

- `Inspector` : selon la sélection —
  - **Clip** : début/fin (nombres, pas de 0,01) ;
  - **plan automatique** : bouton « Retoucher ce plan » qui crée un segment de la durée du plan (`upsertSegment(null, {start, end})`) ;
  - **segment** : type (automatique, 1 personne gauche, 1 personne droite, 2 personnes, image entière, écran partagé seulement si l'intervalle est dans `data.stack_spans`), position (curseur 0–1), zoom (curseur 35 % à 100 % de la hauteur source), « Supprimer la retouche » ;
  - **mot** : texte, début, fin, « Masquer », « Revenir au mot d'origine » (`setWord(index, null)`), « Mot-clé de l'accroche » (`setKeyword`) ;
  - **bande, B-roll, musique** : leurs champs (spec §5), « Supprimer ».
- `StylePanel` : modèle de départ (liste des modèles, `setTemplate`) ; pour chaque réglage (police parmi `data.fonts`, taille, couleur, mot prononcé, contour, ombre, ombre douce, espacement, position verticale, mots à la fois, caractères max, casse, titre affiché, texte du titre, taille et position du titre) : la valeur effective = `overrides[field] ?? templates[template][field]`, une modification envoie `setStyle(field, value)` (pour les champs imbriqués comme `title_bar`, envoyer l'objet partiel : `setStyle("title_bar", {...overrides.title_bar, size})`), un bouton « ↺ » envoie `resetStyle(field)`.
- `AddPanel` : « + Bande » (à la tête de lecture, 3 s, `y` 1560, pleine largeur) ; « + B-roll » et « + Musique » (sélecteur de fichier → `uploadAsset` → `addItem`), erreurs d'import affichées telles que renvoyées par l'API ; liste des fichiers importés.
- `RenderBar` : bouton « Rendre » (désactivé si `!data.source_available` ou enregistrement en cours/en erreur), étape en cours, avertissements du contrôle, puis lecteur `<video>` du rendu et lien « Télécharger » (`/backend` + `render_url`).
- `Editor` : `useReducer(historyReducer, { past: [], present: initialMontage(data), future: [] })`, `useAutosave`, `usePreviewAss`, état de lecture et de position ; raccourcis : Espace (lecture), ←/→ (image précédente/suivante : ± 1/fps), C (coupe : `split` à la tête de lecture), Ctrl+Z / Ctrl+Y (annuler/rétablir), en ignorant les touches quand le focus est dans un champ ; si `!data.source_available` : bandeau « La vidéo source a été supprimée : ce clip est en lecture seule » et aucune action ne modifie le montage ; si l'enregistrement est en conflit : bandeau « Ce montage a été modifié ailleurs » avec un bouton « Recharger ». Mise en page reprise du prototype (`clipfactory/editor/static/editor.css`) dans `editor.css`.

- [ ] **Étape 4 : vérifier**

Lancer : `docker compose run --rm -T web npm test && docker compose run --rm -T web npx tsc --noEmit && docker compose run --rm -T web npm run lint` → tout passe. Puis, sur `http://localhost:3000/clips/13/edit` : modifier un mot, attendre « Enregistré », recharger la page → le mot est conservé ; ajouter une bande ; cliquer « Rendre » → les étapes défilent jusqu'à « Terminé » et le rendu se lit.

- [ ] **Étape 5 : commit**

```bash
git add web
git commit -m "feat(web): panneaux de retouche, imports et rendu depuis l'éditeur"
```

---

### Tâche 14 : test de bout en bout, retrait du prototype, documentation

**Fichiers :**
- Créer : `web/e2e/test_editor.py`
- Modifier : `compose.yaml` (service `e2e`), `clipfactory/api/app.py` (retirer `_mount_editor`), `README.md`
- Supprimer : `clipfactory/editor/`

**Interfaces :**
- Consomme : la pile complète (`api`, `worker-gpu`, `worker-io`, `web`).

- [ ] **Étape 1 : écrire le test de bout en bout**

```python
# web/e2e/test_editor.py
"""Test de bout en bout de l'éditeur, sur la pile de développement (clip réel déjà analysé).
Lancement : E2E_CLIP_ID=13 docker compose --profile tools run --rm e2e"""
import os
import re

from playwright.sync_api import expect, sync_playwright

BASE = os.environ.get("E2E_BASE_URL", "http://web:3000")
CLIP = int(os.environ["E2E_CLIP_ID"])


def test_edit_save_reload_render():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{BASE}/clips/{CLIP}/edit", wait_until="load")
        expect(page.locator("canvas.preview-frame")).to_be_visible(timeout=20000)
        # corriger le premier mot du clip
        first = page.locator("[data-track=words] .item").filter(has_not=page.locator(".hidden")).first
        first.click()
        page.get_by_label("Texte").fill("Bonjour")
        expect(page.get_by_text("Enregistré")).to_be_visible(timeout=10000)
        page.reload(wait_until="load")
        expect(page.locator("[data-track=words] .item", has_text="Bonjour")).to_have_count(1, timeout=20000)
        # rendre et télécharger
        page.get_by_role("button", name="Rendre").click()
        expect(page.get_by_text("Terminé")).to_be_visible(timeout=600000)
        href = page.get_by_role("link", name="Télécharger").get_attribute("href")
        assert re.search(r"/clips/\d+/render", href)
        assert page.request.get(f"{BASE}{href}").status == 200
        assert errors == []
        browser.close()
```

Adapter les sélecteurs (`data-track`, libellé « Texte ») à ceux réellement posés par `Timeline.tsx` et `Inspector.tsx` : chaque piste porte `data-track="<piste>"`, chaque élément la classe `item`, et le champ texte du mot un `<label>Texte</label>` associé.

Dans `compose.yaml` :

```yaml
  e2e:
    image: mcr.microsoft.com/playwright/python:v1.49.0-noble
    profiles: ["tools"]
    working_dir: /e2e
    volumes: ["./web/e2e:/e2e"]
    environment:
      E2E_BASE_URL: http://web:3000
      E2E_CLIP_ID: ${E2E_CLIP_ID:-13}
    command: sh -c "pip install -q --break-system-packages playwright==1.49.0 pytest && pytest -q test_editor.py"
    depends_on: [web]
```

- [ ] **Étape 2 : lancer le test de bout en bout**

Redémarrer la pile (`docker compose restart api worker-gpu worker-io && docker compose up -d web`), puis :
Lancer : `E2E_CLIP_ID=13 docker compose --profile tools run --rm e2e`
Attendu : `1 passed`. En cas d'échec, regarder la capture et la console (`page.on("console", …)`), corriger le composant fautif et relancer.

- [ ] **Étape 3 : retirer le prototype**

Supprimer `clipfactory/editor/` et, dans `clipfactory/api/app.py`, la fonction `_mount_editor` et son appel. Lancer `docker compose run --rm -T test pytest -q -m "not gpu and not e2e"` → tout passe.

- [ ] **Étape 4 : documentation**

Dans `README.md`, ajouter une section « Éditeur de montage » : lancement (`docker compose up -d web`, ouvrir `http://localhost:3000/clips/<id>/edit`), ce qu'on peut retoucher, raccourcis (Espace, ←/→, C, Ctrl+Z/Ctrl+Y), où vont les fichiers importés, comment lancer les tests web et le test de bout en bout.

- [ ] **Étape 5 : commit**

```bash
git add -A web/e2e compose.yaml clipfactory/api/app.py README.md clipfactory/editor
git commit -m "test(web): bout en bout de l'éditeur ; retrait du prototype"
```

---

## Couverture de la spec (auto-relecture)

| Spec | Tâches |
|---|---|
| §5 modèle, règles, versions, fichiers importés | 1, 2, 8 |
| §6.1 plage élargie et analyse enchaînée | 3, 7, 8 |
| §6.2–6.5 plan, mots, modèle, sous-titres et bandes | 3, 4 |
| §6.6 B-roll | 5, 7 |
| §6.7 son (voix, effets, musique avec baisse, son du B-roll) | 6, 7 |
| §6.8 sortie (remplacement atomique, debug, planche) | 7 (handler existant conservé) |
| §6.9 contrôle informatif | 7 |
| §7 API | 8 |
| §8 éditeur (aperçu, timeline, panneaux, confort, rendu) | 9, 10, 11, 12, 13 |
| §9 erreurs | 1, 7, 8, 11, 13 |
| §10 tests (modèle, moteur, fidélité, API, éditeur) | 1–8, 10–14 |
| §11 critères de succès | 13 (vérification manuelle), 14 |
