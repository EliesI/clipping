# Données de pilotage du choix des clips — plan de mise en œuvre

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** enregistrer côté serveur ce que les utilisateurs font des moments proposés et des clips (choix, lectures,
téléchargements, retouches) et en tirer les indicateurs A/B/C par version de l'algorithme (`clip stats`).

**Architecture:** une table d'événements en ajout seul (`feedback_event`) alimentée par un petit module
`clipfactory/feedback.py` appelé dans la transaction de chaque action, sous un point de sauvegarde pour ne jamais
bloquer l'action ; la version de l'algorithme (`algo`) est calculée une fois par processus et posée sur les
propositions ; une commande `clip stats` lit les événements (comptes exclus retirés).

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, Postgres (JSONB), Typer.

**Spec:** `docs/superpowers/specs/2026-10-05-donnees-choix-design.md`

## Global Constraints
- Branche `feat/donnees-choix` (tirée de develop) ; conventional commits **en français**, sujet court, corps 1–3
  lignes ; **aucune mention de Claude ni Co-Authored-By** ; jamais de push ni de fusion sans accord.
- Tout dans Docker : `docker compose run --rm -T test pytest -q <fichiers>`. Jamais de `.env*` lu ni affiché.
- Peu de tests, ciblés. Commentaires et textes en français, style des fichiers voisins.
- Tête Alembic actuelle : `a4d6f8b2c1e3`.
- Comptes bêta inclus ; exclus : comptes du banc (`clip bench`) et comptes marqués (`exclude_from_stats`).
- `clip_viewed` : au plus un par compte, clip et jour ; `clip_downloaded` : au plus un par compte, clip et heure.
- Conservation 24 mois ; effacement avec le compte (`ON DELETE CASCADE`).
- Un événement non écrit ne bloque jamais l'action (point de sauvegarde, erreur journalisée).

## Review Focus
1. Écriture d'un événement qui échoue (contrainte, JSON invalide) au milieu de la validation de l'écran de choix →
   les passages sont quand même créés et facturés (le point de sauvegarde n'annule que l'événement).
2. Validation refusée (402 solde insuffisant, 409 déjà choisi) → aucun `choice_made` enregistré.
3. Compte supprimé → ses événements disparaissent ; moment ou clip supprimé → l'événement reste (`SET NULL`).
4. Lecture dans la page par le navigateur en plusieurs requêtes (Range) → un seul `clip_viewed` par jour.
5. `clip stats` sans aucun événement → sortie lisible avec des zéros, pas d'erreur de division.

Tests : 1 et 2 en tâche 2, 3 en tâche 1, 4 en tâche 3, 5 en tâche 4.

---

### Task 1: table, colonnes, module `feedback` et version de l'algorithme

**Files:**
- Create: `clipfactory/feedback.py`, migration `clipfactory/migrations/versions/b8e1d3f5a7c9_feedback.py`
  (down_revision `a4d6f8b2c1e3`)
- Modify: `clipfactory/db/models.py` (`FeedbackEvent`, `AppUser.exclude_from_stats`, `Moment.algo`),
  `clipfactory/bench.py` (compte du banc : `exclude_from_stats=True`), `clipfactory/alerts.py` (`housekeeping` :
  purge 24 mois)
- Test: `tests/test_feedback.py`

**Interfaces:**
- Produces:
  - `FeedbackEvent` : `id`, `at` (défaut `now()`), `user_id` (FK `app_user.id` `CASCADE`), `video_id`, `clip_id`,
    `moment_id` (FK `SET NULL`, nullables), `kind: str(30)`, `data: dict` (JSONB, défaut `{}`), `algo: str(80) | None`.
    Index `(kind, at)` et `(user_id)`.
  - `feedback.record(s, kind: str, *, user_id: int, video_id=None, clip_id=None, moment_id=None, data=None,
    algo=None) -> bool` — écrit sous `s.begin_nested()` ; False (et journal) en cas d'erreur.
  - `feedback.recent(s, kind, user_id, clip_id, within: timedelta) -> bool` — un événement identique existe-t-il
    dans la fenêtre (pour la déduplication).
  - `feedback.algo_version() -> str` — `f"{propose}|{sha8(config/moments.yaml)}|{CF_REVISION or 'dev'}"`, mis en
    cache (fonction `lru_cache`).
  - `feedback.purge(s, older_than=timedelta(days=730)) -> int`.

- [ ] **Step 1: tests** — `record` écrit une ligne ; `record` avec `data` non sérialisable (`{"x": object()}`) renvoie
  False **et la transaction reste utilisable** (un `s.add` suivi de `commit` fonctionne) ; compte supprimé →
  événements supprimés, clip supprimé → `clip_id` nul ; `purge` retire une ligne vieille de 25 mois et garde une de
  23 mois ; `algo_version()` a trois morceaux séparés par `|`. Migration : `tests/db/test_migrations.py` passe.
- [ ] **Step 2:** lancer → échec.
- [ ] **Step 3: implémentation** — module avec docstring en français (but, RGPD, jamais bloquant) :

```python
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
```
  `algo_version` lit `load_prompt("propose")[1]`, le SHA-256 du fichier `settings.config_dir / "moments.yaml"`
  (« absent » s'il n'existe pas) et `os.environ.get("CF_REVISION", "dev")[:12]`. Purge appelée dans
  `alerts.housekeeping`. `bench.py` : `exclude_from_stats=True` à la création du compte du banc.
- [ ] **Step 4:** tests verts (+ `tests/test_alerts.py`, `tests/test_bench*.py` s'ils existent).
- [ ] **Step 5: Commit** — `feat(données): journal des événements de pilotage du choix`

### Task 2: événement `choice_made` et version sur les propositions

**Files:**
- Modify: `clipfactory/moments_choice.py` (`choose`), `clipfactory/pipeline/preanalyze.py` (`compute` renvoie
  `algo` ; `apply_result` le pose sur chaque `Moment`)
- Test: `tests/api/test_moments_api.py` (ajouts)

**Interfaces:**
- Consumes: `feedback.record`, `feedback.algo_version` (Task 1).

- [ ] **Step 1: tests** (helpers existants `long_video`, `propose` du fichier) :
  - 5 propositions (2 cochées d'office), validation de 3 dont une cochée d'office + 1 plage à la main → un seul
    `choice_made` : `data["proposals"]` a 5 entrées triées par `rank` 1..5 (ordre de `start_s`, celui de l'écran),
    `checked` vrai pour les 3, `prechecked` recopié, `data["manual"] == [{"start_s": a, "end_s": b}]` ; les 3 moments
    ont `selected=True`.
  - Solde insuffisant (402) ou deuxième validation (409) → aucun `choice_made` de plus.
  - `feedback.record` remplacé par une fonction qui lève → la validation réussit (201) et les passages existent.
  - `preanalyze.apply_result` avec `result["algo"] = "p|c|r"` → moments créés avec `algo == "p|c|r"` (résultat
    sans `algo`, ancienne image RunPod → `algo` nul, pas d'erreur).
- [ ] **Step 2:** lancer → échec.
- [ ] **Step 3: implémentation** — dans `choose`, après la création réussie des passages et la réservation des
  crédits (donc jamais sur un 402/409) :

```python
    shown = s.scalars(select(Moment).where(Moment.video_id == video.id, Moment.proposal.is_(True))
                      .order_by(Moment.start_s)).all()
    chosen = {m.id for m in picked}
    for m in picked:
        m.selected = True
    feedback.record(s, "choice_made", user_id=user.id, video_id=video.id, algo=shown[0].algo if shown else None,
                    data={"proposals": [{"moment_id": m.id, "rank": i, "score": m.score, "prechecked": m.prechecked,
                                         "checked": m.id in chosen, "sources": [x.get("detail") for x in m.sources],
                                         "start_s": m.start_s, "end_s": m.end_s} for i, m in enumerate(shown, 1)],
                          "manual": [{"start_s": a, "end_s": b} for a, b in extra],
                          "range": [video.range_start_s, video.range_end_s]})
```
  `preanalyze.compute` : ajouter `"algo": feedback.algo_version()` au résultat ; `apply_result` :
  `algo=result.get("algo")` sur chaque `Moment`.
- [ ] **Step 4:** tests verts (+ `tests/pipeline/test_preanalyze.py`).
- [ ] **Step 5: Commit** — `feat(données): choix de l'écran des moments enregistré`

### Task 3: événements des clips (prêt, lu, téléchargé, retouché)

**Files:**
- Modify: `clipfactory/pipeline/qa.py` (`apply_result`), `clipfactory/api/app.py` (`clip_render`),
  `clipfactory/api/editor.py` (`render_montage`)
- Test: `tests/test_feedback_clips.py`

**Interfaces:**
- Consumes: `feedback.record`, `feedback.recent`, `feedback.algo_version` (Task 1).

- [ ] **Step 1: tests**
  - QA qui passe un clip en `to_review` → `clip_ready` avec `start_s`, `end_s`, `duration_s`, `qa_score`,
    `passage` ; QA qui le rejette (`auto_rejected`) → rien.
  - `GET /clips/{id}/render` deux fois (dont une avec un en-tête `Range`) → un seul `clip_viewed` ; avec
    `download=1` deux fois → un seul `clip_downloaded` (`data["edited"]` faux sans montage).
  - Montage enregistré avec `trim` décalé de +2 s au début et −1 s à la fin, puis `POST
    /clips/{id}/montage/render` → `clip_edited` avec `start_delta_s == 2`, `end_delta_s == -1`, `render_n == 1`.
  Reprendre la mise en place des tests existants de `clip_render` et de l'éditeur (`grep -rn "montage/render\|
  /render" tests/api | head`).
- [ ] **Step 2:** lancer → échec.
- [ ] **Step 3: implémentation**
  - `qa.apply_result` : si l'état final est `TO_REVIEW` et que la vidéo a un propriétaire → `record(s,
    "clip_ready", user_id=owner, video_id=clip.video_id, clip_id=clip.id, algo=feedback.algo_version(), data={...})`.
  - `clip_render` : `kind = "clip_downloaded" if download else "clip_viewed"`, fenêtre 1 h ou 24 h ;
    `if not feedback.recent(s, kind, user.id, c.id, window): record(...); s.commit()` — le compte vient de
    `owned_clip` (l'admin par jeton n'a pas de compte : ne rien enregistrer).
  - `render_montage` : `start_delta_s = round(montage.trim.start - clip.start_s, 2)`, `end_delta_s =
    round(montage.trim.end - clip.end_s, 2)`, `subtitles_changed = bool(montage.words)`, `layout_changed =
    bool(montage.framing)`, `render_n` = nombre de `clip_edited` déjà enregistrés pour ce clip + 1.
- [ ] **Step 4:** tests verts (+ tests existants de l'éditeur et de `clip_render`).
- [ ] **Step 5: Commit** — `feat(données): lectures, téléchargements et retouches des clips enregistrés`

### Task 4: `clip stats`, exclusions et mention RGPD

**Files:**
- Create: `clipfactory/stats.py` (calcul pur, testable)
- Modify: `clipfactory/cli.py` (groupe `stats` : `show`, `exclude`, `include`), `config/legal.yaml` ou les pages
  de confidentialité FR/EN (là où la politique est rédigée : `grep -rn "confidentialit" config web/messages | head`)
- Test: `tests/test_stats.py`

**Interfaces:**
- Consumes: `FeedbackEvent`, `AppUser.exclude_from_stats` (Task 1), formats `data` des tâches 2 et 3.
- Produces: `stats.compute(s, since: datetime) -> dict[str, dict]` (clé : `algo`, ou `"toutes"` pour le total) avec
  `proposals`, `checked_rate`, `checked_rate_by_rank` (`"1-3"`, `"4-6"`, `"7+"`), `prechecked_unchecked_rate`,
  `manual_per_10`, `screens_with_manual_rate`, `clips_ready`, `downloaded_rate`, `viewed_rate`,
  `never_used_7d_rate`, `edited_rate`, `start_delta_median`, `end_delta_median`, `users`, `videos`.

- [ ] **Step 1: tests** — événements fabriqués : 2 écrans de choix (10 propositions, 4 cochées dont 1 au rang 8, 1
  cochée d'office laissée, 2 ajouts à la main sur un écran), 3 clips prêts dont 2 téléchargés, 1 retouché (+2 s /
  −1 s) → valeurs attendues (`checked_rate == 0.4`, `manual_per_10 == 2.0`, `downloaded_rate ≈ 0.667`,
  `start_delta_median == 2`) ; mêmes événements d'un compte `exclude_from_stats` → ignorés ; **base vide → tous les
  taux à 0 et `users == 0`, sans erreur** ; `clip stats show` s'exécute (sortie texte) et `--json` renvoie du JSON.
- [ ] **Step 2:** lancer → échec.
- [ ] **Step 3: implémentation** — requêtes sur `feedback_event` joint à `app_user` (`exclude_from_stats = false`),
  calcul en Python (volumes faibles) ; divisions protégées (`x / n if n else 0`). CLI : `clip stats show [--depuis
  30] [--json]`, `clip stats exclude <email>`, `clip stats include <email>`. Mention RGPD FR/EN : « mesure de l'usage
  des clips proposés (choix, lectures, téléchargements, retouches) pour améliorer le choix des moments ; données
  internes, conservées 24 mois, jamais revendues ni transmises ».
- [ ] **Step 4:** tests verts (+ tests des pages légales s'ils vérifient le texte).
- [ ] **Step 5: Commit** — `feat(données): indicateurs clip stats et mention dans la politique de confidentialité`

### Task 5: vérification
- [ ] Suites Python et web complètes (Docker).
- [ ] Relecture indépendante de la branche, correctifs.
- [ ] Push et fusion **sur accord de l'utilisateur** ; déploiement par l'utilisateur (une migration, aucune image
  RunPod requise : sans nouvelle image, `algo` des propositions reste nul jusqu'à la prochaine release RunPod) ;
  `clip stats show` en prod après quelques jours.
