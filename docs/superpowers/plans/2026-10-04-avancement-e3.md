# E3 — Avancement lisible et e-mails par lot — plan de mise en œuvre

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** l'utilisateur voit où en est son lot (étapes, temps restant, puis vrai pourcentage) et reçoit un seul
e-mail quand ses moments sont prêts et un seul quand tout son lot de clips est rendu.

**Architecture:** phase 1 sans changement des workers : l'avancement est déduit des tâches en base et les durées de
référence viennent de `usage_cost` ; une route légère `/me/progress` alimente un composant client qui interroge
seulement pendant une activité. Phase 2 : une colonne `task.progress` remplie par `progress.report()` via trois
destinataires (RunPod `progress_update` relu par le répartiteur, signal de vie du PC, écriture directe en local).

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, Postgres (JSONB), RunPod Serverless, Next.js 16 + next-intl, vitest.

**Spec:** `docs/superpowers/specs/2026-10-04-avancement-e3-design.md`

## Global Constraints
- Branche `feat/e3-avancement` (tirée de develop) ; conventional commits **en français**, sujet court, corps 1–3
  lignes ; **aucune mention de Claude ni Co-Authored-By** ; jamais de push ni de fusion sans accord.
- Tout dans Docker : `docker compose run --rm -T test pytest -q <fichiers>` ; web : `docker compose run --rm -T web
  npx vitest run <fichiers>` (ou la commande du `package.json`). Jamais de `.env*` lu ni affiché.
- Peu de tests, ciblés ; l'utilisateur essaie lui-même le parcours en prod.
- Textes du site et des e-mails en FR et EN ; commentaires du code en français, style des fichiers voisins.
- Interrogation du site : 10 s, puis 30 s après 10 min, arrêt après 1 h, onglet visible seulement.
- Tête Alembic actuelle : `e7a2c4f9b1d3` (D2).
- Phase 1 (tâches 1–5) livrable et déployable seule ; phase 2 (tâches 6–9) ensuite, avec une nouvelle image RunPod.

## Review Focus
1. Deux passages d'un lot qui finissent dans deux transactions concurrentes → un seul e-mail (verrou de la parente).
2. Passage en échec définitif (ingest refusé par YouTube) alors que les autres réussissent → l'e-mail du lot part
   quand même, avec le nombre de clips réussis.
3. Compte supprimé ou parente sans propriétaire → aucun e-mail, aucune erreur dans la tâche.
4. Historique `usage_cost` vide (nouvelle installation) → temps restant calculé avec les valeurs par défaut, jamais
   négatif, jamais nul tant qu'il reste du travail.
5. Avancement RunPod d'une tentative précédente (tâche reprise) → ignoré, ne remplace pas celui de la tentative en
   cours.

Chaque point a son test dans la tâche propriétaire (1 : points 1–3 ; 3 : point 4 ; 7 : point 5).

---

## Phase 1

### Task 1: « Clips prêts » une fois par lot

**Files:**
- Modify: `clipfactory/notifications.py` (`clips_ready`)
- Modify: `clipfactory/pipeline/graph.py` (`update_video_state`, `on_final_failure`)
- Modify: `config/emails/clips_ready.fr.txt`, `config/emails/clips_ready.en.txt` (formulation « ton lot » inchangée
  si elle convient déjà : vérifier, le `count` devient celui du lot)
- Test: `tests/test_notifications_lot.py`

**Interfaces:**
- Produces: `notifications.video_finished(s: Session, video: Video) -> bool` — appelée chaque fois qu'une vidéo
  atteint `DONE` ou un état final ; renvoie True si un e-mail a été mis en file. `clips_ready(s, video)` reste pour
  une vidéo sans parent.

- [ ] **Step 1: tests**

```python
# tests/test_notifications_lot.py — fixtures existantes : sf, session, profile ; utilisateur créé ici
from clipfactory.db.models import AppUser, Clip, ClipState, EmailOutbox, Moment, Video, VideoState
from clipfactory.notifications import video_finished


def _user(s):
    u = AppUser(email="a@example.com", username="alex", password_hash="x", notify_clips_ready=True)
    s.add(u); s.flush(); return u


def _lot(s, profile, user, states):
    parent = Video(url="https://www.youtube.com/watch?v=p", profile_id=profile.id, owner_id=user.id,
                   state=VideoState.DONE, title="Ma rediff")
    s.add(parent); s.flush()
    kids = []
    for st in states:
        k = Video(url=parent.url, profile_id=profile.id, owner_id=user.id, parent_id=parent.id, passage=True, state=st)
        s.add(k); s.flush()
        if st == VideoState.DONE:
            m = Moment(video_id=k.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="t", flags=[],
                       selected=True, prompt_version="v")
            s.add(m); s.flush()
            s.add(Clip(video_id=k.id, moment_id=m.id, state=ClipState.TO_REVIEW))
        kids.append(k)
    s.flush()
    return parent, kids


def _mails(s):
    return s.query(EmailOutbox).filter(EmailOutbox.template == "clips_ready").all()


def test_one_mail_when_whole_lot_finished(session, profile):
    u = _user(session)
    parent, kids = _lot(session, profile, u, [VideoState.DONE, VideoState.PROCESSING, VideoState.DONE])
    assert not video_finished(session, kids[0])          # un passage encore en cours
    kids[1].state = VideoState.FAILED                    # échec définitif d'un passage (Review Focus 2)
    assert video_finished(session, kids[1])
    assert not video_finished(session, kids[2])          # déjà notifié
    (m,) = _mails(session)
    assert m.context["count"] == "2" or m.context["count"] == 2
    assert parent.notified_at is not None and all(k.notified_at is not None for k in kids)


def test_lot_all_failed_sends_nothing(session, profile):
    u = _user(session)
    _, kids = _lot(session, profile, u, [VideoState.FAILED, VideoState.NO_CLIPS])
    assert not video_finished(session, kids[1])
    assert _mails(session) == []


def test_orphan_lot_sends_nothing(session, profile):
    u = _user(session)
    parent, kids = _lot(session, profile, u, [VideoState.DONE])
    parent.owner_id = None
    kids[0].owner_id = None
    assert not video_finished(session, kids[0])          # Review Focus 3


def test_short_video_unchanged(session, profile):
    u = _user(session)
    v, _ = _lot(session, profile, u, [])
    v.notified_at = None
    m = Moment(video_id=v.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="t", flags=[],
               selected=True, prompt_version="v")
    session.add(m); session.flush()
    session.add(Clip(video_id=v.id, moment_id=m.id, state=ClipState.TO_REVIEW)); session.flush()
    assert video_finished(session, v)
    assert len(_mails(session)) == 1
```

Plus un test de concurrence (Review Focus 1) dans le même fichier, sur deux sessions de `sf` : deux passages
terminés en parallèle (threads, chacun `video_finished` puis `commit`) → une seule ligne `clips_ready`. S'inspirer
des tests de concurrence existants (`grep -rn "Thread\|Barrier" tests | head`).

Adapter les noms des champs obligatoires de `AppUser`/`Moment`/`Clip` aux modèles réels (`clipfactory/db/models.py`)
et aux fixtures de `tests/conftest.py`.

- [ ] **Step 2:** `docker compose run --rm -T test pytest -q tests/test_notifications_lot.py` → échec (fonction
  absente).

- [ ] **Step 3: implémentation**

```python
# clipfactory/notifications.py
FINAL = (VideoState.DONE, VideoState.FAILED, VideoState.NO_CLIPS, VideoState.DUPLICATE)


def video_finished(s: Session, video: Video) -> bool:
    """Vidéo arrivée à un état final : source courte → « clips prêts » comme avant ; passage → e-mail unique du lot
    quand tous les passages de la parente sont finis (verrou de la parente : deux passages qui finissent ensemble
    ne l'envoient qu'une fois)."""
    if video.parent_id is None:
        return clips_ready(s, video) if video.state == VideoState.DONE else _mark(video)
    video.notified_at = video.notified_at or datetime.now(timezone.utc)
    parent = s.get(Video, video.parent_id, with_for_update=True, populate_existing=True)
    if parent is None or parent.notified_at is not None:
        return False
    s.flush()
    kids = s.scalars(select(Video).where(Video.parent_id == parent.id)).all()
    if any(k.state not in FINAL for k in kids):
        return False
    parent.notified_at = datetime.now(timezone.utc)
    if parent.owner_id is None:
        return False
    owner = s.get(AppUser, parent.owner_id)
    n = s.scalar(select(func.count()).select_from(Clip).where(
        Clip.video_id.in_([k.id for k in kids]), Clip.state != ClipState.AUTO_REJECTED))
    if owner is None or not owner.notify_clips_ready or n == 0:
        return False
    mailer.queue(s, owner.email, "clips_ready", owner.locale, username=owner.username, title=parent.title or "—",
                 count=n, link=site_links.link("clips", owner.locale),
                 settings_link=site_links.link("settings", owner.locale, onglet="notifications"))
    return True


def _mark(video: Video) -> bool:
    video.notified_at = video.notified_at or datetime.now(timezone.utc)
    return False
```

Dans `graph.update_video_state` : remplacer l'appel `clips_ready(s, video)` par `video_finished(s, video)` ; et
dans la branche de retour anticipé, si `video.state in _FINAL_VIDEO_STATES and video.notified_at is None`, appeler
`video_finished(s, video)` avant `return` (couvre `NO_CLIPS` de `select`, `DUPLICATE` d'`ingest`). Dans
`on_final_failure`, après `video.state = VideoState.FAILED`, appeler `video_finished(s, video)` (import local comme
l'existant).

- [ ] **Step 4:** tests de la tâche + `tests/pipeline tests/test_notifications*.py tests/api/test_moments_api.py`
  verts.

- [ ] **Step 5: Commit** — `fix(notifications): un seul e-mail « clips prêts » par lot de passages`

### Task 2: e-mail « Tes moments sont prêts »

**Files:**
- Create: `config/emails/moments_ready.fr.txt`, `config/emails/moments_ready.en.txt`
- Modify: `clipfactory/mailer.py` (`TEMPLATES`, `UNSUBSCRIBE`), `clipfactory/notifications.py`,
  `clipfactory/pipeline/preanalyze.py` (`apply_result`), `clipfactory/cli.py` (aperçus `clip mail preview`)
- Test: `tests/test_notifications_lot.py` (ajouts)

**Interfaces:**
- Produces: `notifications.moments_ready(s: Session, video: Video, count: int) -> bool`.

- [ ] **Step 1: tests** — vidéo parente en `PREANALYZING`, `apply_result` simulé avec 3 propositions → une ligne
  `moments_ready` dont `context["link"]` finit par `/app/videos/<id>/moments` et `count == 3` ; avec
  `notify_clips_ready=False` → aucune ligne ; 0 proposition → aucune ligne. Appeler `moments_ready` directement pour
  les deux premiers cas et `preanalyze.apply_result` pour le dernier (résultat `{"proposals": [], "missing": [],
  "input_tokens": 0, "output_tokens": 0, "brain_backend": "x", "brain_model": "m", "prompt_version": "v",
  "source_key": None}`).

- [ ] **Step 2:** lancer → échec.

- [ ] **Step 3: implémentation**

`config/emails/moments_ready.fr.txt` (même format que `clips_ready.fr.txt` : en-têtes `Subject`, `Preheader`,
`Button`, ligne vide, corps avec `$username`, `$title`, `$count`) :

```
Subject: Tes moments sont prêts à choisir
Preheader: $count moments trouvés dans « $title »
Button: Choisir mes moments

Salut $username,

On a trouvé $count moments dans « $title ». Coche ceux que tu veux en clips : chaque clip coûte 6 crédits.
```

`moments_ready.en.txt` : `Subject: Your moments are ready to pick`, `Preheader: $count moments found in “$title”`,
`Button: Pick my moments`, corps « Hi $username, we found $count moments in “$title”. Tick the ones you want as
clips: each clip costs 6 credits. »

`mailer.py` : ajouter `"moments_ready"` à `TEMPLATES` et à `UNSUBSCRIBE`.

```python
# clipfactory/notifications.py
def moments_ready(s: Session, video: Video, count: int) -> bool:
    """Pré-analyse terminée avec des propositions : lien direct vers l'écran de choix (même réglage que « clips
    prêts »)."""
    if video.owner_id is None or count == 0:
        return False
    owner = s.get(AppUser, video.owner_id)
    if owner is None or not owner.notify_clips_ready:
        return False
    mailer.queue(s, owner.email, "moments_ready", owner.locale, username=owner.username, title=video.title or "—",
                 count=count, link=site_links.link("moments", owner.locale, video_id=video.id),
                 settings_link=site_links.link("settings", owner.locale, onglet="notifications"))
    return True
```

`site_links.link` : vérifier qu'une page « moments » existe ; sinon ajouter l'entrée qui produit
`{site}/{locale}/app/videos/{video_id}/moments` (suivre le style des entrées voisines et la traduction des chemins
de next-intl, cf. `web/src/i18n/routing.ts`).

`preanalyze.apply_result` : après `video.state = VideoState.CHOOSING`, appeler
`moments_ready(s, video, len(result["proposals"]))` (import local).

`cli.py` (aperçus) : ajouter `"moments_ready": {"username": "Alex", "title": "Ma rediff du samedi", "count": 12,
"link": link("clips"), "settings_link": link("settings")}` à côté de `clips_ready`.

- [ ] **Step 4:** tests verts + `tests/test_mailer*.py` (rendu de tous les modèles, s'il existe).

- [ ] **Step 5: Commit** — `feat(notifications): e-mail « tes moments sont prêts »`

### Task 3: calcul de l'avancement et route `/me/progress`

**Files:**
- Create: `clipfactory/progress_view.py`
- Modify: `clipfactory/api/me.py` (route)
- Test: `tests/test_progress_view.py`, `tests/api/test_me_progress.py`

**Interfaces:**
- Produces:
  - `STEP_OF: dict[str, str]` — type de tâche → étape affichée (`ingest`/`ingest_remote` → `download`,
    `transcribe` → `transcribe`, `select`/`metadata`/`refine` → `choose`, `analyze` → `crop`, `render` → `render`,
    `qa` → `check`).
  - `reference_s(s: Session) -> dict[str, float]` — durée moyenne par type (50 dernières lignes `usage_cost` de
    chaque type), cache module de 600 s ; défauts `DEFAULT_S = {"ingest": 80, "ingest_remote": 80, "transcribe": 11,
    "select": 7, "metadata": 10, "refine": 1, "analyze": 47, "render": 58, "qa": 15}`.
  - `preanalysis_rate(s: Session) -> float` — moyenne `duration_ms/1000 / preanalysis_s` des 20 dernières
    pré-analyses (`usage_cost.kind == "preanalyze"` joint à `video`), défaut `0.13`.
  - `user_progress(s: Session, user_id: int, now: datetime | None = None) -> dict` — `{"lots": [...], "searches":
    [...]}` au format de la spec §4.3.
- Chaîne de référence d'un clip : `CHAIN = ["ingest", "transcribe", "select", "metadata", "refine", "analyze",
  "render", "qa"]`.

- [ ] **Step 1: tests**

```python
# tests/test_progress_view.py
from datetime import datetime, timedelta, timezone

from clipfactory import progress_view as pv


def test_eta_uses_defaults_and_never_negative(session, profile):
    pv._cache.clear()
    refs = pv.reference_s(session)                         # historique vide : défauts (Review Focus 4)
    assert refs["render"] == 58
    now = datetime.now(timezone.utc)
    # tâche de rendu commencée il y a 10 min (bien au-delà de la référence) : au moins 10 % de la référence
    assert pv.remaining_s(refs, "render", started_at=now - timedelta(minutes=10), now=now) == 58 * 0.1 + 15
    assert pv.remaining_s(refs, None, started_at=None, now=now) == sum(refs[k] for k in pv.CHAIN)
```

```python
# tests/api/test_me_progress.py — lot de 3 passages : 1 clip prêt, 1 en rendu (tâche running), 1 en file
# (tâche ingest pending) → ready == 1, total == 3, steps == ["ready", "render", "queued"], eta_s > 0 ;
# un autre compte ne voit rien ; parente en PREANALYZING (preanalysis_s=1664, tâche preanalyze running depuis 60 s)
# → searches[0]["eta_s"] ≈ 1664*0.13 - 60 (±5) et 0 < pct <= 95.
```

Écrire ce test API sur le modèle des tests de `tests/api/` qui appellent une route `/me/...` avec un compte
connecté (réutiliser leur fixture de client authentifié).

- [ ] **Step 2:** lancer → échec.

- [ ] **Step 3: implémentation** (`clipfactory/progress_view.py`, docstring de module en français) :
  - `remaining_s(refs, kind, started_at, now)` : si `kind is None` (rien commencé) → somme de toute la chaîne ;
    sinon `max(refs[kind] - écoulé, 0.1 * refs[kind])` + somme des types suivants dans `CHAIN`.
  - `user_progress` : parentes du compte (`Video.owner_id == user_id`) ayant des enfants dont au moins un n'est pas
    final (`notifications.FINAL`) → un lot ; sources courtes en `QUEUED`/`PROCESSING` → lot d'un seul clip.
    Une requête pour les enfants, une pour leurs tâches ouvertes (`OPEN_TASK_STATES`, `video_id` ou `clip_id`),
    une pour les clips. Étape d'un enfant : vidéo finale avec clip non rejeté → `ready` ; finale sans clip →
    `dropped` ; sinon tâche ouverte la plus avancée dans `CHAIN` : `running` → `STEP_OF[kind]`, `pending` jamais
    commencée et aucune tâche terminée de la chaîne → `queued`, sinon l'étape de la tâche. `n` = rang de l'enfant
    (ordre des id, à partir de 1). `eta_s = ceil(somme des remaining_s / max(1, runpod_max_inflight))`.
  - Recherches : vidéos du compte en `PREANALYZING` ; `estimated = preanalysis_s * preanalysis_rate(s)` ;
    `elapsed` depuis `started_at` de la tâche `preanalyze` (0 si pas commencée) ; `eta_s = max(estimated -
    elapsed, 30)` ; `pct = min(95, int(100 * elapsed / estimated))`.
  - Route dans `api/me.py` : `@router.get("/me/progress")` → `user_progress(s, current_user(request, s).id)`.

- [ ] **Step 4:** tests verts.

- [ ] **Step 5: Commit** — `feat(avancement): étapes et temps restant des lots (/me/progress)`

### Task 4: affichage sur le site

**Files:**
- Create: `web/src/components/app/progress/ProgressWatcher.tsx`, `web/src/components/app/progress/LotProgress.tsx`,
  `web/src/components/app/progress/SearchProgress.tsx`, `web/src/lib/progress.ts` (types + `fetchProgress`)
- Modify: `web/src/app/[locale]/app/clips/page.tsx`, `web/src/components/app/moments/MomentPicker.tsx`,
  `web/messages/fr.json`, `web/messages/en.json`
- Test: `web/src/components/app/progress/LotProgress.test.tsx`

**Interfaces:**
- Consumes: `GET /me/progress` (Task 3).
- Produces: `type Progress = { lots: Lot[]; searches: Search[] }` dans `web/src/lib/progress.ts`.

- [ ] **Step 1: test vitest** — `LotProgress` rendu avec un lot `{ready: 3, total: 10, eta_s: 240, clips: [...]}`
  → texte « 3 clips prêts sur 10 », « ≈ 4 min », une ligne par clip avec le libellé de l'étape, barre
  `role="progressbar"` à `aria-valuenow=30`. `eta_s: 40` → « moins d'une minute ». S'inspirer de
  `ClipCard.test.tsx` pour le rendu avec next-intl.

- [ ] **Step 2:** lancer → échec.

- [ ] **Step 3: implémentation**
  - `ProgressWatcher` (client) : props `{ initial: Progress | null; children?: never }` ; même rythme que
    `ActivityWatcher` (`FAST_MS = 10_000`, `SLOW_MS = 30_000`, `SLOW_AFTER_MS = 10 min`, `STOP_AFTER_MS = 1 h`,
    onglet visible) ; garde l'état `Progress`, rend les `LotProgress` / `SearchProgress` ; `router.refresh()` quand
    `ready` d'un lot augmente, qu'un lot ou une recherche disparaît ; s'arrête quand `lots` et `searches` sont vides.
  - Page « Mes clips » : charger `/me/progress` avec les vidéos (`apiGet<Progress>("/me/progress")` dans le même
    `Promise.all`) ; si non vide, afficher `<ProgressWatcher initial={...} />` au-dessus de la liste **à la place** de
    `ActivityWatcher` ; garder `ActivityWatcher` seulement pour les rendus à la demande (clip `rendering` hors lot).
  - `MomentPicker` en `preanalyzing` : remplacer le bloc d'attente par `SearchProgress` (titre « Recherche des
    moments… », « ≈ n min restantes », barre) alimenté par `/me/progress` (même rythme que l'interrogation actuelle).
  - Libellés FR/EN (`progress.*`) : `queued` « En file d'attente » / « Queued », `download` « Téléchargement… » /
    « Downloading… », `transcribe` « Transcription… » / « Transcribing… », `choose` « Choix du moment… » /
    « Picking the moment… », `crop` « Recadrage… » / « Reframing… », `render` « Rendu… » / « Rendering… », `check`
    « Vérification… » / « Checking… », `ready` « Prêt » / « Ready », `dropped` « Écarté » / « Dropped » ;
    `lotSummary` « {ready} clips prêts sur {total} » ; `eta` « ≈ {min} min restantes » ; `etaSoon` « moins d'une
    minute » ; `clipN` « Clip {n} ».

- [ ] **Step 4:** vitest des composants touchés vert ; `npm run build` (dans Docker) sans erreur de types.

- [ ] **Step 5: Commit** — `feat(web): avancement des lots et de la recherche des moments`

### Task 5: vérification de la phase 1
- [ ] Suite Python et web complètes (dans Docker).
- [ ] Essai local : une vidéo courte et un lot de 2 passages (worker local ou prod après déploiement) ; vérifier un
  seul e-mail « clips prêts » (`clip mail preview` / table `email_outbox`) et l'e-mail « moments prêts ».
- [ ] Relecture indépendante de la phase 1, correctifs ; push et fusion **sur accord de l'utilisateur** ; déploiement
  par l'utilisateur.

## Phase 2

### Task 6: colonne `task.progress` et `progress.report()`

**Files:**
- Create: `clipfactory/progress.py`, migration `clipfactory/migrations/versions/<rev>_task_progress.py`
  (down_revision `e7a2c4f9b1d3`)
- Modify: `clipfactory/db/models.py` (`Task.progress: Mapped[dict | None] = mapped_column(JSONB)`),
  `clipfactory/queue.py` (`claim`, `fail` : `task.progress = None`), `clipfactory/gpu_jobs.py` (fin de tâche :
  `progress = None`), `clipfactory/workers/run.py` (fin de tâche locale)
- Test: `tests/test_progress_report.py`

**Interfaces:**
- Produces:
  - `progress.report(step: str, pct: float) -> None` — sans effet si aucun destinataire ; au plus un envoi toutes
    les `MIN_INTERVAL_S = 5.0` s, sauf `pct >= 100` ; ne lève jamais (erreurs journalisées en debug).
  - `progress.use(sink: Callable[[dict], None] | None) -> None` — installe le destinataire du processus (None :
    retire) ; `report` lui passe `{"step": step, "pct": int(round(pct)), "at": iso8601}`.
  - `progress.last() -> dict | None` — dernier avancement (pour le signal de vie du PC).

- [ ] **Step 1: tests** — avec un destinataire liste et une horloge simulée (`monkeypatch` de `time.monotonic`) :
  3 appels en 2 s → 1 envoi ; appel à 100 % → envoyé ; destinataire qui lève → `report` ne lève pas ; sans
  destinataire → rien. Migration : `tests/db/test_migrations.py` existant passe (montée/descente).

- [ ] **Step 2:** lancer → échec.

- [ ] **Step 3: implémentation** — module simple à état global (`_sink`, `_last_sent`, `_last`), docstring en
  français. Migration : `op.add_column("task", sa.Column("progress", postgresql.JSONB(), nullable=True))` /
  `op.drop_column("task", "progress")`.

- [ ] **Step 4:** tests verts (+ `tests/test_queue.py`).

- [ ] **Step 5: Commit** — `feat(avancement): colonne task.progress et progress.report`

### Task 7: faire remonter l'avancement (RunPod, PC, local)

**Files:**
- Modify: `clipfactory/workers/runpod_handler.py`, `clipfactory/gpu_dispatch.py` (`poll`), `clipfactory/gpu_jobs.py`,
  `clipfactory/workers/remote.py`, `clipfactory/api/workers.py` (`heartbeat`), `clipfactory/workers/run.py`
- Test: `tests/test_gpu_dispatch.py` (ajout), `tests/api/test_workers_api.py` (ajout)

**Interfaces:**
- Consumes: `progress.use`, `progress.last` (Task 6).
- Produces: `gpu_jobs.progress_job(sf, task_id: int, attempts: int, progress: dict) -> bool` — écrit
  `task.progress` seulement si la tâche est `running` avec cette tentative (sinon False, Review Focus 5) ;
  `HeartbeatIn(TaskRef)` avec `progress: dict | None = None`.

- [ ] **Step 1: tests**
  - Répartiteur : client RunPod simulé dont `status()` renvoie `{"status": "IN_PROGRESS", "output": {"step":
    "render", "pct": 45, "at": "…"}}` → `task.progress["pct"] == 45` après `tick()` ; même chose avec une tentative
    différente (tâche reprise : `attempts` en base ≠ celui de `gpu_job`) → `progress` inchangé.
  - API : `POST /workers/heartbeat` avec `progress` → enregistré ; sans → inchangé.

- [ ] **Step 2:** lancer → échec.

- [ ] **Step 3: implémentation**
  - `runpod_handler` : au début du traitement d'une tâche, `progress.use(lambda p: runpod.serverless.progress_update(job, p))`, `progress.use(None)` dans un `finally`.
  - `gpu_dispatch.poll` : dans la branche `status in RUNNING`, si `isinstance(st.get("output"), dict) and "step" in
    st["output"]` → `gpu_jobs.progress_job(self.sf, task_id, attempts, st["output"])`.
  - `remote.py` : le signal de vie envoie `{"task_id", "attempts", "progress": progress.last()}` ; destinataire
    installé = mémorisation seule (`progress.use(lambda p: None)` suffit, `last()` garde la valeur).
  - `api/workers.heartbeat` : si `body.progress` → `gpu_jobs.progress_job(...)`.
  - `workers/run.py` (worker local, accès base) : destinataire qui écrit `task.progress` dans une session courte.

- [ ] **Step 4:** tests verts (+ `tests/test_gpu_jobs.py`, `tests/api/test_workers_api.py`).

- [ ] **Step 5: Commit** — `feat(avancement): avancement remonté par RunPod, le PC et le worker local`

### Task 8: points de mesure dans les étapes longues

**Files:**
- Modify: le rendu (boucle de fabrication des images : `grep -rn "def render\|frames" clipfactory/pipeline/render |
  head`), le recadrage (`clipfactory/pipeline/analyze*.py`, boucle de suivi), la transcription Whisper
  (`clipfactory/pipeline/transcribe.py` et `moments/detect.py:transcribe_file`, boucle des segments), la
  pré-analyse (`moments/detect.py` : avant chaque signal)
- Test: `tests/test_progress_report.py` (ajout : un rendu ou une boucle simulée appelle `report` avec des pourcentages
  croissants jusqu'à 100)

- [ ] **Step 1: test** — destinataire liste, fonction de boucle la plus simple à isoler (ex. la transcription Whisper
  avec un modèle simulé renvoyant 3 segments sur une durée de 30 s) → pourcentages croissants, dernier = 100.
- [ ] **Step 2:** lancer → échec.
- [ ] **Step 3: implémentation** — appels `progress.report(step, pct)` :
  rendu `("render", images_faites / total * 100)` ; recadrage `("crop", images_suivies / total * 100)` ;
  transcription `("transcribe", fin_segment / durée * 100)` ; pré-analyse : `("viewer_clips", 0)`, `("chat", 0)`,
  `("audio", x)` pendant le téléchargement/l'analyse du son, `("transcript", x)` pendant Whisper, `("brain", 0)`
  avant Opus. Aucun changement de résultat des étapes.
- [ ] **Step 4:** tests verts + tests du pipeline existants inchangés (`tests/pipeline`).
- [ ] **Step 5: Commit** — `feat(avancement): points de mesure du rendu, du recadrage, de la transcription et de la recherche`

### Task 9: afficher le vrai pourcentage

**Files:**
- Modify: `clipfactory/progress_view.py`, `web/src/lib/progress.ts`, `LotProgress.tsx`, `SearchProgress.tsx`,
  `web/messages/*.json`
- Test: `tests/test_progress_view.py`, `LotProgress.test.tsx` (ajouts)

- [ ] **Step 1: tests** — `user_progress` : tâche `running` avec `progress = {"step": "render", "pct": 45, "at":
  now - 10 s}` → `clips[i]["pct"] == 45` ; `at` vieux de 2 min → pas de `pct` ; recherche avec `{"step": "audio",
  "pct": 62}` → `searches[0]["sub_step"] == "audio"` et `pct == 62`. Web : « Rendu… 45 % » affiché.
- [ ] **Step 2:** lancer → échec.
- [ ] **Step 3: implémentation** — `FRESH_S = 60` ; `pct` et `sub_step` ajoutés quand frais ; la barre de recherche
  prend `pct` réel sinon l'estimation (plafond 95 %). Libellés : `viewer_clips` « Clips des spectateurs… »,
  `chat` « Lecture du chat… », `audio` « Écoute du son… », `transcript` « Transcription… », `brain` « Choix des
  moments par l'IA… » (+ EN).
- [ ] **Step 4:** tests verts.
- [ ] **Step 5: Commit** — `feat(avancement): pourcentage réel des étapes et de la recherche`

### Task 10: vérification de la phase 2
- [ ] Suites complètes ; relecture indépendante de la phase 2 ; correctifs.
- [ ] Push et fusion sur accord ; déploiement par l'utilisateur ; **nouvelle image RunPod** (« New Release » avec
  `ghcr.io/eliesi/clipy-gpu:<sha>`) ; essai réel : un lot de 3 clips et une recherche de moments, pourcentages
  visibles.
