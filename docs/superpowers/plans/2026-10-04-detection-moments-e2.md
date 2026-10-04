# E2 — Écran de choix des moments et nouvelle tarification — plan de mise en œuvre

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (choisi par l'utilisateur : exécution native).

**Goal:** une vidéo longue est pré-analysée (détection E1), l'utilisateur coche des moments, seuls ces passages sont
téléchargés et traités ; 6 crédits par clip ; forfait mensuel de pré-analyse puis 1 crédit / 2 min ; clips
utilisables un par un.

**Architecture:** la vidéo longue (« parente ») passe par une tâche GPU `preanalyze` (détection E1 sur le worker) qui
enregistre les propositions dans `moment` (`sources`, `prechecked`, `proposal`) et la met à l'état `choosing`. La
validation crée une **vidéo enfant par passage** (`parent_id`, plage = moment ± 45 s, `passage=True`, 6 crédits) qui
suit le pipeline existant ; la sélection d'un passage garde toujours son meilleur moment (comme une source courte).
Le worker GPU prend les tâches d'un clip en profondeur (QA > rendu > analyse > reste) pour livrer clip par clip.

**Spec:** `docs/superpowers/specs/2026-10-04-detection-moments-design.md` (§1, §7) + décisions validées le 2026-10-04 :
seuil « longue » = durée > `max_duration_s` du profil ; vidéo courte = 6 crédits ; enfants titrés
« <titre parent> · h:mm:ss » ; plage toujours possible pour la pré-analyse ; pas de miniatures ni d'e-mail (E3).

## Global Constraints
- Branche `feat/detection-moments` ; conventional commits FR ; aucune attribution Claude ; Docker pour tout.
- `CLIP_CREDITS = 6` ; forfait de pré-analyse par formule dans `config/landing.yaml` (`preanalysis_h` : 1.5 / 5 / 15) ;
  dépassement `ceil(minutes_hors_forfait / 2)` crédits ; marge de passage `PASSAGE_PAD_S = 45`.
- Remboursement si échec avant la sélection (règle existante `on_final_failure`) ; pré-analyse échouée → remboursée.
- Peu de tests, ciblés ; l'utilisateur essaie lui-même le parcours.

## Review Focus
1. Deux validations simultanées du même écran → une seule série de passages (verrou + état `choosing` vérifié).
2. Solde insuffisant pour tous les moments cochés → 402 sans rien créer.
3. Passage en bord de vidéo (début < 45 s, fin > durée) → plage bornée à [0, durée].
4. Abonné sans période (packs seuls) → forfait 0, tout en crédits.
5. Vidéo envoyée (fichier) → pré-analyse sur le fichier stocké, passages découpés dans ce fichier.

---

### Task 1: Modèle de données et migration
- `VideoState` : + `PREANALYZING = "preanalyzing"`, `CHOOSING = "choosing"`.
- `TaskKind` : + `PREANALYZE = "preanalyze"` (dans `GPU_KINDS`, facturé GPU) ; registry → `clipfactory.pipeline.preanalyze:preanalyze`.
- `Video` : + `parent_id` (FK video, SET NULL, index), `passage: bool = False`, `preanalysis_s: int | None`
  (secondes analysées), `preanalysis_credits: int = 0`.
- `Moment` : + `sources: JSONB = []`, `prechecked: bool = False`, `proposal: bool = False` (proposition d'écran de choix,
  temps dans la vidéo d'origine).
- Migration Alembic depuis `e8a2c4f6b913` ; test : `tests/db/test_migrations.py` existant passe (upgrade/downgrade).

### Task 2: Ordre des tâches clip par clip
- `queue.claim` : `order_by(priority, Task.id)` avec `case(qa→0, render→1, analyze→2, else→3)`.
- Test `tests/test_queue.py` : deux clips, tâches refine/analyze/render créées en largeur → la prochaine prise est la
  plus avancée.

### Task 3: Tarification (crédits)
- `clipfactory/pricing.py` : `CLIP_CREDITS = 6`, `preanalysis_quota_s(s, user) -> int` (forfait de la formule active,
  0 sans abonnement actif ; `unlimited` → infini), `preanalysis_used_s(s, user) -> int` (somme `preanalysis_s` des
  vidéos du compte créées depuis le début de période = `current_period_end - 1 mois`), `preanalysis_cost(s, user,
  seconds) -> (included_s, credits)`.
- `Plan` (landing.py) : + `preanalysis_h: float = 0` ; `config/landing.yaml` : 1.5 / 5 / 15.
- `/billing/balance` : + `preanalysis_left_s` (None si illimité).
- Tests : `tests/test_pricing.py` (forfait restant, dépassement arrondi, packs seuls = 0).

### Task 4: API d'ajout et de choix
- `probe` : + `mode` (`"choose"` si durée (de la plage par défaut) > `max_duration_s` du profil deviné, sinon
  `"direct"`) — le client recalcule selon la plage ; + `GET /me/preanalysis/quote?seconds=` → `{included_s, credits,
  left_s}`.
- `POST /me/videos` : si durée de plage > `max_duration_s` du profil → vidéo parente `PREANALYZING`,
  `preanalysis_s`, réserve `preanalysis_credits` (peut être 0), tâche `PREANALYZE` ; sinon → `credits_reserved =
  CLIP_CREDITS`, flux actuel (`passage=False`). Réponse + `mode`.
  - Attention : `ingest` compare la durée réelle à `credits_reserved` minutes : remplacer ce garde par la durée de la
    plage demandée (± 1 min) pour les vidéos directes et les passages.
- `GET /me/videos/{id}/moments` (propriétaire) → `{state, title, duration_s, range_start_s, moments:[{id, start_s,
  end_s, score, title, reason, hook, sources, prechecked}]}` (propositions triées par heure).
- `POST /me/videos/{id}/moments` `{moment_ids: [int], extra: [{start_s, end_s}]}` : verrou du solde + vidéo `FOR
  UPDATE`, état `CHOOSING` exigé (409 sinon), au moins 1 passage, extra 10–90 s ; réserve `6 × n` (402 sinon) ; crée
  une vidéo enfant par passage (`url`/`source_path` du parent, plage ±45 s bornée, `parent_id`, `passage=True`,
  `profile_id` du parent, titre « parent · h:mm:ss », `credits_reserved=6`) + `reserve` + tâche d'ingestion ; parent →
  `DONE`. Réponse `{created: n}`.
- `/me/videos` : + `state`, `parent_id` ; les parentes en `PREANALYZING`/`CHOOSING` apparaissent sans clips.
- Tests `tests/api/test_moments_api.py` : long → parente + PREANALYZE ; choix → enfants + 6 × n crédits ; 402 ;
  409 si déjà choisi ; plage bornée.

### Task 5: Tâche de pré-analyse et passages
- `clipfactory/pipeline/preanalyze.py` : `preanalyze(s, task)` — source : Twitch VOD → `Source("twitch_vod")`, autre
  lien → `Source("url")`, fichier → télécharge `source_path` dans le workspace → `Source("file")` ; `window` = plage ;
  cache = `cache_dir/moments/<video_id>` ; `detect(..., window=...)` ; écrit une `BrainCall` (stage `propose`) pour
  les coûts ; enregistre chaque proposition en `Moment(proposal=True, selected=False, start_s/end_s` + début de plage`,
  sources=[{kind, detail}], prechecked, score, title_idea, reason, hook="", flags=[], prompt_version)` ; vidéo →
  `CHOOSING` ; aucune proposition → `NO_CLIPS` + remboursement de la pré-analyse.
- `graph.update_video_state` : ne touche pas aux vidéos `CHOOSING`/`PREANALYZING` hors tâches ; `on_final_failure` :
  `PREANALYZE` rembourse comme `INGEST`.
- `select` : `video.passage` → comportement « source courte » (toujours le meilleur moment, ses vraies bornes).
- Tests : `tests/pipeline/test_preanalyze.py` avec `detect` simulé (propositions → moments, état, coût) ;
  `test_select` : passage garde un moment.

### Task 6: Écran de choix et fenêtre d'ajout (web)
- `AddVideoDialog` : si `mode === "choose"` (durée de plage > max du profil) → étape de confirmation « Trouver les
  moments » avec le devis de pré-analyse (`/me/preanalysis/quote`) : « incluse (reste 3 h 20) » ou « N crédits » ;
  après ajout → `router.push(/app/videos/<id>/moments)`. Sinon : coût = 6 crédits.
- Page `web/src/app/[locale]/app/videos/[id]/moments/page.tsx` + composant client `MomentPicker` :
  `PREANALYZING` → message d'attente et rafraîchissement 10 s ; `CHOOSING` → liste (heure, note, titre, raison,
  raisons-pastilles, case), « Tout décocher », ajout manuel (début/fin hh:mm:ss), total « n moments · 6n crédits »,
  solde, bouton « Créer les clips » → POST → `/app/clips`.
- « Mes clips » : bloc des vidéos parentes en `PREANALYZING`/`CHOOSING` avec lien « Choisir les moments » ;
  rafraîchissement automatique 10 s tant qu'un clip est `rendering` ou qu'une parente est en pré-analyse.
- `CreditsMeter` : ligne « Pré-analyse : reste 3 h 20 ».
- i18n FR/EN ; tests vitest minimes (rendu de la liste, total).

### Task 7: Textes
- FAQ landing (`landing.faq.items.credit`) : « 1 clip = 6 crédits ; la recherche des moments est incluse dans ta
  formule (1 h 30 à 15 h par mois), puis 1 crédit pour 2 min ».
- Mail de bienvenue FR/EN : même règle.
- Page tarifs : mention du forfait de pré-analyse par formule.

### Task 8: Vérification
- Suite Python + web complètes ; essai local du parcours sur une rediff courte (≤ 1 h) avec Opus via l'API.
- Relecture indépendante de la branche (E2), correctifs, push.
