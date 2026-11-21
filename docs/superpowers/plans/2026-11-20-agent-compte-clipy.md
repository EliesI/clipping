# Agent du compte TikTok Clipy.fr : plan de construction

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** une nuit sur deux, le PC de l'utilisateur analyse et monte les clips GTA 6 de quatre streamers Twitch, puis la
prod programme 8 publications directes sur le compte TikTok Clipy.fr.

**Architecture:** une « passe » (`agent_run`) est lancée en prod. Elle crée sur le compte de l'utilisateur des vidéos
marquées (`video.agent_run_id`) que seul le worker GPU du PC peut prendre (tâches traitées comme `pc_only`, et worker du
PC filtré sur l'agent). Une boucle de fond du worker-io fait avancer la passe : choix automatique des moments, puis
sélection finale, descriptions, programmation et récapitulatif Telegram. Côté PC : une image GPU avec Claude Code
(abonnement Max) et un script lancé par le planificateur de tâches Windows.

**Tech Stack:** Python 3, FastAPI, SQLAlchemy 2 + Alembic (PostgreSQL), pytest, Docker Compose, API Helix de Twitch,
yt-dlp, Claude Code CLI.

**Spec:** `docs/superpowers/specs/2026-11-20-agent-compte-clipy-design.md`

## Global Constraints

- Streamers (chaîne Twitch, langue) : `domingo` fr, `anyme023` fr, `jltomy` fr, `kaicenat` en.
- Jeu : GTA 6 seulement (catégorie/chapitre Twitch « Grand Theft Auto VI »).
- 8 clips par passe ; créneaux 12:00, 17:00, 19:00, 21:00 heure de Paris (`Europe/Paris`), sur les deux jours qui
  suivent le lancement.
- Variété : jamais deux clips consécutifs du même streamer ; au plus 2 clips par rediffusion.
- Publication : `mode="direct"`, `privacy="PUBLIC_TO_EVERYONE"`, commentaires, duos et collages autorisés,
  `brand_organic=True` (le compte promeut sa propre marque).
- Langue du clip = langue du streamer : sous-titres d'origine ; description et mention en anglais pour `en`.
- Compte porteur : l'utilisateur relié à TikTok « Clipy.fr » (`app_user.id = 2`, déjà `unlimited` et
  `exclude_from_stats` en prod) ; désigné par son e-mail dans la configuration, jamais en dur dans le code.
- IA : recherche des moments sur le PC avec `CF_BRAIN_BACKEND=claude_code` (abonnement) ; affinage (`SELECT`) et
  description restent en prod sur l'API Anthropic. Ni RunPod ni nouvelle dépense pour l'agent.
- Le worker du PC ne prend que les tâches de l'agent ; RunPod ne prend jamais une tâche de l'agent.
- Une passe ne laisse aucune tâche ouverte après son échéance (11:00 Paris le matin qui suit le lancement) : règle de
  déploiement « aucune tâche `state <> 'done'` ».
- Tout dockerisé ; commits conventionnels courts en français, sans attribution Claude ; aucun push sans accord.
- Tests : `docker compose -p clipytest run --rm test pytest <fichiers> -q` (le projet clipytest évite les conteneurs
  fantômes du projet par défaut).

## Review Focus

- Changement d'heure (passe lancée la nuit du passage à l'heure d'hiver ou d'été) : les créneaux restent à 12/17/19/21 h
  heure de Paris. Test dans la tâche 4.
- Moins de 8 clips prêts (peu de lives, PC éteint, quota épuisé) : programmer ce qu'il y a, créneaux restants vides,
  récapitulatif qui le dit ; zéro clip : aucune publication et alerte. Tests dans les tâches 4 et 6.
- Un seul streamer a des clips : la règle « jamais deux consécutifs » ne peut pas tenir, on publie quand même en
  alternant au mieux (la règle est une préférence, pas un blocage). Test dans la tâche 4.
- Rediffusion encore en cours (live pas fini) ou déjà traitée par une passe précédente : ignorée. Tests dans la tâche 3.
- Passe relancée alors qu'une autre est active : refus, pas de doublons de vidéos ni de publications. Test dans la
  tâche 6.

---

### Task 1: Marquage des vidéos de l'agent et file réservée au PC

**Files:**
- Create: `clipfactory/migrations/versions/<rev>_agent_run.py` (down_revision = sortie de `alembic heads`)
- Modify: `clipfactory/db/models.py` (classe `AgentRun`, `Video.agent_run_id`)
- Modify: `clipfactory/queue.py:55-70` (`AGENT_TASK`, `NOT_PC_ONLY`, `claim(..., agent_only=False)`)
- Modify: `clipfactory/moments_choice.py:57-63` (les passages héritent de `agent_run_id`)
- Test: `tests/test_queue.py`, `tests/test_agent_queue.py`

**Interfaces:**
- Produces: `AgentRun` (table `agent_run`) : `id`, `state: str` (`analyzing | scheduling | done | failed`),
  `started_at`, `deadline_at`, `finished_at | None`, `dry_run: bool`, `summary: dict | None` (JSONB), `error | None`.
- Produces: `Video.agent_run_id: int | None` (FK `agent_run.id`, `ondelete="SET NULL"`, index).
- Produces: `queue.AGENT_TASK` (expression SQL vraie si la vidéo de la tâche, ou la vidéo de son clip, a un
  `agent_run_id`) ; `NOT_PC_ONLY` devient faux aussi pour ces tâches ;
  `claim(s, kinds, lease_s, now=None, *, exclude_pc_only=False, youtube_only=False, agent_only=False)`.

- [ ] **Step 1: Tests qui échouent** dans `tests/test_agent_queue.py` :
  `test_agent_task_is_pc_only` (tâche GPU d'une vidéo avec `agent_run_id` : `claim(..., exclude_pc_only=True)` renvoie
  `None`) ; `test_agent_task_claimed_in_youtube_only_mode` (mode runpod du PC : `claim(..., youtube_only=True)` la
  prend) ; `test_agent_only_skips_client_tasks` (une tâche client et une tâche agent prêtes : `agent_only=True` renvoie
  la tâche agent, puis `None`) ; `test_agent_task_of_clip` (tâche `RENDER` avec seulement `clip_id` : reconnue agent) ;
  `test_choose_propagates_agent_run` (`moments_choice.choose` sur une vidéo marquée : chaque passage a le même
  `agent_run_id`).
- [ ] **Step 2: Lancer** `docker compose -p clipytest run --rm test pytest tests/test_agent_queue.py -q` : échecs
  attendus (`AgentRun` inconnu).
- [ ] **Step 3: Implémenter** modèle, migration, `AGENT_TASK` (sur le modèle de la sous-requête `OWNER` déjà présente
  dans `queue.py`), `agent_only`, héritage dans `choose`.
- [ ] **Step 4: Relancer** les tests du step 2 et `tests/test_queue.py tests/test_gpu_jobs.py tests/test_gpu_dispatch.py` :
  tout passe.
- [ ] **Step 5: Commit** `feat(agent): vidéos marquées par passe, réservées au PC`

### Task 2: Worker du PC limité à l'agent

**Files:**
- Modify: `clipfactory/settings.py` (`worker_agent_only: bool = False`)
- Modify: `clipfactory/workers/remote.py:84-90` (corps de `/workers/claim` : `{"kinds": …, "agent_only": True}` si le
  réglage est actif)
- Modify: `clipfactory/api/workers.py:50-92` (`ClaimIn.agent_only: bool = False`, refusé pour le worker `runpod`)
- Modify: `clipfactory/gpu_jobs.py:57-68` (`claim_job(..., agent_only=False)` transmis à `queue.claim`)
- Test: `tests/test_remote_worker.py`, `tests/api/` (fichier existant des workers)

**Interfaces:**
- Consumes: `queue.claim(..., agent_only=...)` (tâche 1).
- Produces: variable `CF_WORKER_AGENT_ONLY=1` côté PC.

- [ ] **Step 1: Tests qui échouent** : `test_remote_claim_sends_agent_only` (client distant avec
  `worker_agent_only=True` : le corps envoyé contient `"agent_only": true`) ; `test_claim_agent_only_endpoint`
  (POST `/workers/claim` avec `agent_only` par un worker `local` : seule la tâche agent sort) ;
  `test_runpod_cannot_claim_agent_tasks` (worker `runpod`, même avec `agent_only` : 204).
- [ ] **Step 2: Lancer** ces tests : échecs attendus.
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Relancer** ces tests et `tests/test_remote_worker.py` en entier : tout passe.
- [ ] **Step 5: Commit** `feat(agent): le worker du PC peut ne prendre que les tâches de l'agent`

### Task 3: Configuration et découverte des rediffusions GTA 6

**Files:**
- Create: `config/agent.yaml`
- Create: `clipfactory/agent/__init__.py`, `clipfactory/agent/config.py`, `clipfactory/agent/discover.py`
- Test: `tests/agent/test_discover.py`

**Interfaces:**
- Produces: `config/agent.yaml` :
  ```yaml
  owner_email: slydeexo@gmail.com
  game: "Grand Theft Auto VI"
  streamers:
    - {login: domingo, lang: fr}
    - {login: anyme023, lang: fr}
    - {login: jltomy, lang: fr}
    - {login: kaicenat, lang: en}
  vods_per_streamer: 2        # les plus récentes de la fenêtre
  moments_per_vod: 3          # passages montés par rediffusion
  clips_per_run: 8
  spares: 2
  slots: ["12:00", "17:00", "19:00", "21:00"]
  timezone: Europe/Paris
  deadline: "11:00"           # le matin qui suit le lancement
  first_window_days: 3        # première passe : rediffusions des 3 derniers jours
  ```
- Produces: `config.load() -> AgentConfig` (pydantic, champs ci-dessus ; `streamers: list[Streamer(login, lang)]`).
- Produces: `discover.game_span(chapters: list[dict], category: str | None, duration_s: float, game: str) ->
  tuple[float, float] | None` : plage de la rediffusion consacrée au jeu.
- Produces: `discover.discover(s, run: AgentRun, cfg: AgentConfig, twitch: TwitchApi, probe: Callable[[str], dict],
  now: datetime) -> list[Video]` : crée les vidéos de la passe (via `api.videos.create_video`, profil `twitch`,
  `kind="gaming"`, `video.agent_run_id = run.id`, `video.language = streamer.lang`).

- [ ] **Step 1: Tests qui échouent** pour `game_span` : chapitres `[{start_time:0,end_time:3600,title:"Just
  Chatting"},{start_time:3600,end_time:20000,title:"Grand Theft Auto VI"}]` → `(3600, 20000)` ; deux blocs GTA séparés
  → le plus long ; aucun chapitre et catégorie « Grand Theft Auto VI » → `(0, duration_s)` ; aucun GTA → `None` ;
  chapitre sans `end_time` → borné à `duration_s`.
- [ ] **Step 2: Tests qui échouent** pour `discover`, avec un faux `TwitchApi.archives` et un faux `probe` :
  `test_discover_skips_live_vod` (`probe` renvoie `is_live: True` → ignorée) ;
  `test_discover_skips_vod_seen_before` (même URL déjà dans une vidéo avec `agent_run_id` → ignorée) ;
  `test_discover_window` (rediffusion plus ancienne que le lancement de la dernière passe `done`, ou que
  `first_window_days` sans passe précédente → ignorée) ; `test_discover_limits_per_streamer` (5 rediffusions GTA → 2
  vidéos, les plus récentes) ; `test_discover_sets_range_and_mark` (plage = `game_span`, `agent_run_id` et `language`
  posés, une tâche `PREANALYZE` créée).
- [ ] **Step 3: Lancer** `pytest tests/agent/test_discover.py -q` : échecs attendus.
- [ ] **Step 4: Implémenter.** Chapitres et catégorie : réponse de `clipfactory.media.probe` (yt-dlp) pour l'URL
  `https://www.twitch.tv/videos/<id>`, clés `chapters`, `categories`, `is_live`. Une erreur Twitch sur une chaîne n'arrête
  pas les autres (journalisée, comptée dans le récapitulatif).
- [ ] **Step 5: Vérifier sur une vraie rediffusion** (dans le conteneur de dev, réseau autorisé) :
  `python -c "from clipfactory.media import probe; i=probe('https://www.twitch.tv/videos/<id GTA récent>'); print(i.get('chapters'), i.get('categories'))"`
  → les chapitres contiennent « Grand Theft Auto VI ». Sinon, adapter `game_span` à ce que yt-dlp renvoie vraiment
  et corriger les tests du step 1.
- [ ] **Step 6: Relancer** les tests : tout passe.
- [ ] **Step 7: Commit** `feat(agent): configuration et découverte des rediffusions GTA 6`

### Task 4: Choix automatique, sélection finale et créneaux

**Files:**
- Create: `clipfactory/agent/select.py`
- Test: `tests/agent/test_select.py`

**Interfaces:**
- Produces: `pick_moments(proposals: list[Moment], span: tuple[float, float], k: int) -> list[int]` : ids des `k`
  propositions de meilleur `score` dont le milieu tombe dans `span`, sans chevauchement de plus de 50 %.
- Produces: `Candidate(clip_id: int, vod: str, streamer: str, score: float)` (dataclass) et
  `final_pick(cands: list[Candidate], n: int, max_per_vod: int) -> list[Candidate]` : ordre de publication.
- Produces: `slots(start: datetime, n: int, times: list[str], tz: str, not_before: datetime) -> list[datetime]` :
  `n` créneaux en UTC, à partir du premier créneau postérieur à `not_before`.

`final_pick` (glouton, la règle des consécutifs est une préférence) :
```
restants = cands triés par score décroissant, en écartant ceux qui dépassent max_per_vod
tant que len(choisis) < n et restants :
    prendre le meilleur restant dont streamer != streamer du dernier choisi ; à défaut, le meilleur restant
```

- [ ] **Step 1: Tests qui échouent** : `test_pick_moments_in_span` (proposition hors plage GTA écartée) ;
  `test_pick_moments_no_overlap` ; `test_final_pick_alternates` (4 streamers, scores mêlés : jamais deux consécutifs) ;
  `test_final_pick_max_per_vod` (3 bons clips de la même rediffusion → 2 retenus) ; `test_final_pick_single_streamer`
  (un seul streamer, 5 clips sur 3 rediffusions, `n=8` → 5 clips, pas d'erreur) ; `test_final_pick_fewer_than_n` ;
  `test_slots_basic` (lancement mardi 01:00 Paris, `not_before` 11:00 → mardi 12/17/19/21 h puis mercredi 12/17/19/21 h,
  en UTC) ; `test_slots_dst` (lancement le dimanche 2026-10-25 01:00, passage à l'heure d'hiver : 12:00 Paris =
  11:00 UTC) ; `test_slots_skips_past` (`not_before` à 13:00 → premier créneau 17:00).
- [ ] **Step 2: Lancer** `pytest tests/agent/test_select.py -q` : échecs attendus.
- [ ] **Step 3: Implémenter** (`zoneinfo.ZoneInfo`).
- [ ] **Step 4: Relancer** : tout passe.
- [ ] **Step 5: Commit** `feat(agent): choix des moments, sélection variée et créneaux de publication`

### Task 5: Description en anglais pour les streamers anglophones

**Files:**
- Modify: `clipfactory/caption.py:21,40-42,45` (`assemble(..., lang: str = "fr")`, `generate(..., lang: str = "fr")`)
- Test: `tests/test_caption.py`

**Interfaces:**
- Produces: `caption.generate(s, clip, *, clipy: bool, lang: str = "fr", brain=None) -> dict` ; en anglais la ligne de
  crédit est `🎬 Stream by {channel} — clip made with Clipy (clipy.fr)`, en français elle ne change pas.

- [ ] **Step 1: Tests qui échouent** : `test_assemble_english_credit` (texte exact ci-dessus) ;
  `test_assemble_french_unchanged` ; `test_generate_passes_language` (faux cerveau : le prompt reçu contient
  `en`/`anglais` quand `video.language == "en"`).
- [ ] **Step 2: Lancer** `pytest tests/test_caption.py -q` : échecs attendus.
- [ ] **Step 3: Implémenter.** Si le prompt `prompts/caption/v2.md` n'impose pas déjà d'écrire dans `$language`, y
  ajouter la consigne (nouvelle version `v3`, et le test de version de prompt suit).
- [ ] **Step 4: Relancer** : tout passe.
- [ ] **Step 5: Commit** `feat(caption): description et crédit en anglais pour les streams anglophones`

### Task 6: La passe : lancement, avancement, programmation, récapitulatif

**Files:**
- Create: `clipfactory/agent/run.py`, `clipfactory/agent/__main__.py`
- Modify: `clipfactory/workers/run.py:30,181-195` (boucle `agent.run.loop`, `BACKGROUND_LOOPS = 6`)
- Test: `tests/agent/test_run.py`

**Interfaces:**
- Consumes: tâches 1 à 5 ; `social.account_for`, `social.fresh_token`, `tiktok.creator_info(token,
  private_only=False)`, `social.create_post`, `social.PostRequest`, `api.me.current_render`, `pilotage.notify`,
  `moments_choice.choose`.
- Produces: `start(s, now, *, dry_run=False) -> AgentRun` (refus `AgentBusy` si une passe est `analyzing` ou
  `scheduling`) ; `tick(s, now) -> None` ; `loop(sf, interval_s=300)` ; CLI
  `python -m clipfactory.agent lancer [--sans-publier]` et `python -m clipfactory.agent etat`.

`tick` pour chaque passe active :
1. `analyzing` : chaque vidéo parente de la passe en `CHOOSING` → `choose(s, video, owner, pick_moments(...))` ; si
   aucune proposition dans la plage, la vidéo passe en `DONE` sans passage.
2. Passe prête quand plus aucune tâche ouverte sur ses vidéos (parentes et passages), ou quand `now >= deadline_at`
   → `scheduling`. À l'échéance, les tâches encore ouvertes de la passe passent à l'état terminal d'annulation de la
   file (celui qu'utilise déjà l'annulation d'une vidéo) et leurs vidéos en échec, pour ne rien laisser d'ouvert.
3. `scheduling` : candidats = clips des passages de la passe au rendu prêt (`current_render` non nul, état
   `to_review`) ; `final_pick(cands, clips_per_run + spares, 2)` ; les `clips_per_run` premiers reçoivent un créneau
   (`slots(..., not_before=max(now, 11:00 Paris) + 10 min)`), une description (`caption.generate(clipy=True,
   lang=…)`) et, hors `dry_run`, une publication (Global Constraints). Une erreur sur un clip passe au remplaçant
   suivant. Puis `done` et récapitulatif Telegram : nombre de rediffusions par streamer, clips programmés (heure,
   streamer, titre, lien du clip sur le site), créneaux vides, erreurs.
4. Exception dans une passe : `failed`, `error` rempli, alerte Telegram ; les autres passes ne sont pas touchées.

- [ ] **Step 1: Tests qui échouent** (faux Twitch, faux TikTok, faux cerveau, via les aides de `tests/helpers.py`) :
  `test_start_refuses_when_active` ; `test_tick_chooses_moments` (parente en `CHOOSING` → passages créés et marqués) ;
  `test_tick_waits_for_open_tasks` ; `test_tick_deadline_closes_open_tasks` (après l'échéance : plus aucune tâche
  `state <> 'done'` sur la passe) ; `test_scheduling_creates_posts` (8 publications `direct`, `PUBLIC_TO_EVERYONE`,
  `brand_organic`, aux créneaux attendus, description avec la mention Clipy) ; `test_scheduling_dry_run` (aucune
  publication, récapitulatif envoyé) ; `test_scheduling_fewer_clips` (3 clips prêts → 3 publications, récapitulatif
  « 5 créneaux vides ») ; `test_scheduling_zero_clips_alerts` ; `test_post_error_uses_spare` ;
  `test_run_failure_isolated`.
- [ ] **Step 2: Lancer** `pytest tests/agent/test_run.py -q` : échecs attendus.
- [ ] **Step 3: Implémenter** `run.py`, `__main__.py` et la boucle du worker-io.
- [ ] **Step 4: Relancer** ces tests puis `./scripts/test.sh` : tout passe.
- [ ] **Step 5: Commit** `feat(agent): passe de l'agent, de la découverte à la programmation`

### Task 7: Côté PC : image avec Claude Code, worker et lancement planifié

**Files:**
- Create: `docker/gpu.agent.Dockerfile` (`FROM ghcr.io/eliesi/clipy-gpu:${CLIPY_TAG}` + Node 22 +
  `npm install -g @anthropic-ai/claude-code`)
- Modify: `compose.gpu.yaml` (service `worker-gpu` construit depuis `gpu.agent.Dockerfile` ; variables
  `CF_WORKER_AGENT_ONLY: "1"`, `CF_BRAIN_BACKEND: claude_code` ; volume `${HOME}/.claude:/root/.claude` et
  `${HOME}/.claude.json:/root/.claude.json` pour l'abonnement)
- Create: `scripts/agent-nuit.sh` (démarre `docker compose -f compose.gpu.yaml up -d`, attend que `clip gpu status`
  voie le worker, puis lance la passe en prod par SSH :
  `ssh "$CLIPY_SSH" 'cd /srv/clipy && docker compose -f compose.prod.yaml exec -T api python -m clipfactory.agent lancer'`,
  `CLIPY_SSH` par défaut `clipy@76.13.4.171`)
- Create: `docs/agent.md` (installation : planificateur de tâches Windows tous les 2 jours à 01:00, action
  `wsl.exe -d <distribution> -- /home/elies/projets/clipping/scripts/agent-nuit.sh`, option « réveiller l'ordinateur »,
  mise en veille désactivée la nuit ; commandes `etat`, `--sans-publier` ; comment arrêter l'agent)
- Test: `tests/test_deploy_files.py` (compose.gpu.yaml valide), `tests/test_deploy_scripts.py` (script exécutable,
  `set -euo pipefail`)

- [ ] **Step 1: Tests qui échouent** : `compose.gpu.yaml` contient `CF_WORKER_AGENT_ONLY` et le montage `.claude` ;
  `scripts/agent-nuit.sh` existe, est exécutable et commence par `set -euo pipefail`.
- [ ] **Step 2: Lancer** ces tests : échecs attendus.
- [ ] **Step 3: Implémenter** les fichiers.
- [ ] **Step 4: Relancer** les tests et `./scripts/check-deploy.sh` : tout passe.
- [ ] **Step 5: Vérifier l'abonnement dans l'image** : `docker compose -f compose.gpu.yaml run --rm worker-gpu claude -p
  "réponds ok" --output-format json` → réponse « ok » sans demande de connexion. Le jeton `.env.gpu` n'est jamais lu :
  l'utilisateur y ajoute lui-même ce qui manque, si besoin.
- [ ] **Step 6: Commit** `feat(agent): worker du PC avec Claude Code et lancement planifié`

### Task 8: Première passe à blanc, coût mesuré, mise en service

Aucun code ; à faire avec l'utilisateur, après fusion et déploiement (avec son accord, règles habituelles).

- [ ] **Step 1:** lancer une passe `--sans-publier` à la main ; suivre `python -m clipfactory.agent etat` et
  `clip gpu status`.
- [ ] **Step 2:** au matin, vérifier : récapitulatif Telegram reçu, clips cohérents (GTA 6, cadrage, langue), aucune
  tâche ouverte, appels API de la passe (`brain_call` des vidéos de la passe, étapes `select` et `caption`) → coût réel
  comparé aux 5-10 €/mois prévus, à annoncer à l'utilisateur.
- [ ] **Step 3:** avec son accord, activer la tâche planifiée Windows (passes réelles).
- [ ] **Step 4:** mettre à jour la mémoire `project-agent-compte-clipy` (état, commandes, coût mesuré).
