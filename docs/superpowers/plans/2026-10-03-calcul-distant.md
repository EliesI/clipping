# D2 — Calcul distant (RunPod Serverless + PC de l'utilisateur) — plan d'implémentation

> **Pour les agents :** sous-compétence requise : superpowers:subagent-driven-development (recommandé) ou
> superpowers:executing-plans. Les étapes utilisent des cases (`- [ ]`).

**Objectif :** les étapes GPU (transcription, ajustement, analyse, rendu, contrôle qualité) tournent hors du VPS —
sur RunPod Serverless (L4, payé à la seconde) et/ou sur le PC de l'utilisateur — sans qu'aucun worker GPU n'accède
à la base ; le coût réel de chaque tâche est enregistré et rapproché chaque jour de la facture RunPod ; `clip bench`
mesure le coût par minute de source et par crédit avant l'ouverture.

**Architecture :** chaque étape GPU est coupée en trois temps (`clipfactory/pipeline/steps.py`) : `build_inputs(s,
task)` (serveur, lit la base), `compute(inputs, ws)` (worker GPU, sans base, fichiers par le stockage) et
`apply_result(s, task, result)` (serveur, écrit la base). Le handler local appelle les trois à la suite en faisant
passer entrées et résultat par JSON, exactement comme un worker distant. `clipfactory/gpu_jobs.py` réserve une tâche
avec ses entrées, renouvelle le bail et applique le résultat puis enchaîne, dans une transaction ; il sert à l'API
des workers (`/workers/*`, jeton, pour le PC) et au répartiteur RunPod (`clipfactory/gpu_dispatch.py`, fil du
worker-io : `/run`, `/status`, bail, au plus 3 tâches en vol). Le mode (`runpod` | `local` | `hybride`) est stocké
en base (`clip gpu mode`). L'image `clipy-gpu` sert à RunPod (point d'entrée `runpod_handler`) et au PC
(`CF_WORKER_REMOTE=1`, `compose.gpu.yaml`). Le pont provisoire de D4 (base publiée pour le PC) disparaît.

**Technologies :** Python 3.12, FastAPI, SQLAlchemy/Alembic, PostgreSQL, httpx, SDK `runpod` 1.12 (image GPU
seulement), RunPod Serverless (API `api.runpod.ai/v2` et `rest.runpod.io/v1/billing/endpoints`), Cloudflare R2,
Docker Compose, Caddy, GitHub Actions + GHCR.

**Spec :** `docs/superpowers/specs/2026-10-03-calcul-distant-design.md`
**S'appuie sur :** D1 (`blobstore`, `workspace`, clés), D3 (`usage_cost`, `clip usage`), D4 (`compose.prod.yaml`,
`deploy/Caddyfile`, `.env.prod.example`, alertes `admin_alert`, CI `images.yml`, `deploy-remote.sh`, pont
`deploy/compose.tunnel.yaml`) — voir `docs/superpowers/plans/2026-10-03-mise-en-ligne.md`.

## Avant de commencer

D2 se code sur `feat/calcul-distant`, tirée de `feat/mise-en-ligne` **une fois D4 terminé** (tâches de code 1 à 18
de D4 commitées, `git status` propre) :

```bash
git switch feat/mise-en-ligne && git status --short   # rien
git switch -c feat/calcul-distant
docker compose run --rm test alembic heads             # une seule tête (d6f1a3c8e2b7 au moment du plan)
```

Si la tête Alembic n'est plus `d6f1a3c8e2b7`, mettre la tête affichée dans `down_revision` de la migration de la
tâche 1. Si D4 a changé un fichier cité ici (`deploy-remote.sh`, `images.yml`, `tests/test_deploy_*.py`…), appliquer
la même intention sur le texte réel.

## Contraintes globales

- Tout dans Docker : tests Python `docker compose run --rm test pytest …` (GPU : `docker compose --profile tools run
  --rm test-gpu pytest -m gpu …`) ; après une modification Python, les conteneurs en marche ne la voient qu'après
  `docker compose restart api worker-io worker-gpu`. Aucune nouvelle dépendance pour l'image de développement : le
  SDK `runpod` n'est installé que dans `docker/gpu.prod.Dockerfile` (extra `runpod` de `pyproject.toml`) ; le code
  ne l'importe que dans `runpod_handler.main()`.
- **Tâches Python strictement séquentielles** (base `clip_test`, bucket `clipy-test`, dossiers partagés) : une seule
  tâche à la fois lance `pytest`. Voir « Ordre et parallélisme ».
- Commits en français, conventional commits, messages courts, **aucune mention de Claude**, jamais de `git push` ni
  de fusion sans l'accord explicite de l'utilisateur, demandé à chaque fois.
- **Ne jamais lire, afficher ni modifier `.env`, `.env.staging`, `.env.prod`, `.env.gpu`, `.env.gpu-prod`.** Aucun
  secret dans le dépôt (les modèles `*.example` n'ont que des valeurs vides ou de développement).
- Ne pas modifier le compte réel `elieshariate@outlook.fr` (pseudo slydux) ni ses données ; `clip bench` refuse tout
  compte dont l'adresse ne commence pas par `bench`.
- **Aucun appel réseau à RunPod dans les tests** : client injecté (`httpx.MockTransport`) ou `tests/gpu_fakes.py`
  (`FakeRunPod`). Les tests n'écrivent que dans un bucket `clipy-test…`.
- **Les tests existants du pipeline sont la référence de la séparation calcul/application : aucun n'est modifié**
  (seuls changent `tests/test_settings.py`, `tests/test_costs.py` et les tests de déploiement, pour les nouveaux
  réglages). Ils doivent rester verts à chaque tâche 2, 3, 4.
- Valeurs exactes : `CF_GPU_MODE` = `runpod` | `local` | `hybride` (vide : `runpod` en prod, `local` ailleurs),
  `CF_RUNPOD_MAX_INFLIGHT=3`, `CF_RUNPOD_EXECUTION_TIMEOUT_S=1800` (ttl RunPod = délai + 3600 s),
  `CF_RUNPOD_EUR_PER_SECOND=0.000165` (L4 ≈ 0,69 $/h × 0,86), `CF_LOCAL_GPU_EUR_PER_HOUR=0` (remplace
  `CF_GPU_EUR_PER_HOUR`), `CF_REMOTE_LEASE_S=120`, `CF_DISPATCH_INTERVAL_S=5`, signe de vie du worker distant toutes
  les 20 s, attente à vide 5 s, PC « présent » s'il a donné signe de vie depuis moins de 60 s, renfort hybride
  au-delà de 3 tâches GPU prêtes, alerte `runpod_down` après 5 min d'indisponibilité en mode `runpod`, nouvel
  essai d'envoi 60 s après une panne, facture relue toutes les heures (3 derniers jours), `STEPS_VERSION = 1`.
- Messages exacts : 401 `jeton de worker requis` ; 409 `bail perdu : tâche reprise ailleurs` (heartbeat) et
  `bail perdu : résultat ignoré` (complete, fail) ; 409 `RunPod non configuré (CF_RUNPOD_API_KEY,
  CF_RUNPOD_ENDPOINT_ID)` (mode runpod/hybride sans clé).
- Routes : `/workers/claim|heartbeat|complete|fail` (en prod : `https://clipy.fr/backend/workers/*`, envoyé par
  Caddy directement à l'API) ; `/admin/gpu`, `/admin/gpu/mode`, `/admin/runpod-billing`, `/admin/bench`,
  `/admin/bench/start`, `/admin/bench/{video_id}` (jeton d'administration, fermées depuis Internet par Caddy).

## Review Focus

1. **Résultats identiques local / distant** : `run_local` fait passer entrées et résultat par JSON ; les tests
   existants de `tests/pipeline/` passent sans modification (tâches 2–4) et le test « refine distant = refine local »
   compare les bornes au flottant près (tâche 7).
2. **Bail et idempotence** : `complete` rejoué pour la même tentative → 200 `already` sans second effet ni second
   coût ; tentative périmée → 409 ; le répartiteur annule le travail RunPod dont il a perdu le bail (tâches 5, 6, 8).
3. **Aucun accès à la base côté worker GPU** : le cycle distant tourne avec `get_engine` piégé (tâches 7, 12), le
   service `worker-gpu-distant` a une adresse de base invalide, `compose.gpu.yaml` et `.env.gpu.example` n'ont
   aucune variable de base, le pont `compose.tunnel.yaml` est supprimé et retiré au déploiement (tâche 11).
4. **Bascule hybride** : PC vu il y a plus de 60 s et tâche au bail expiré → RunPod la reprend ; PC vu récemment et
   ≤ 3 tâches prêtes → rien n'est envoyé ; > 3 → renfort ; plafond de 3 tâches en vol respecté (tâche 8).
5. **Coût réel** : `usage_cost.worker` = `runpod` | `local`, `billed_ms` = `executionTime`, `gpu_eur` =
   `billed_ms` × tarif ; rapprochement jour par jour avec une facture simulée (tâches 1, 5, 9).

## Ordre et parallélisme

File unique (Python, séquentielle) : **1 → 2 → 3 → 4 → 5 → 6 → 7 → 8 → 9 → 10 → 11 → 12 → 13**.

- 2, 3, 4 touchent les handlers du pipeline (tests vidéo lents) ; 5 dépend de 2 (`steps.step`) ; 6 de 5 ; 7 de 6 ;
  8 de 5 et 7 (`execute`) ; 9 de 8 ; 10 de 9 (`/admin/gpu`) ; 11 de 6 et 7 ; 12 de 7 ; 13 de tout.
- Seul parallélisme sûr : pendant la tâche 12 (tests GPU, longs), un second agent peut **rédiger** `docs/runpod.md`
  (tâche 13, étape 1) — aucun `pytest`, aucun fichier Python touché ; il ne commite qu'après la fin de la tâche 12.
- Partie B (avec l'utilisateur) : tâche 14 (préparation RunPod/R2/jetons) peut se faire à tout moment, sans toucher
  au dépôt ; tâche 15 après la tâche 13 et après les fusions accordées.

## Écarts assumés par rapport à la spec

- **RunPod n'appelle pas l'API** : le répartiteur pousse la charge utile (`/run`) et lit le résultat (`/status`) ;
  la machine RunPod n'a donc besoin ni de jeton ni d'accès au VPS. Le jeton `runpod` (`CF_WORKER_TOKEN_RUNPOD`) est
  accepté par `/workers/*` pour une éventuelle machine RunPod permanente en mode tirage, mais n'est pas utilisé par
  le flux normal.
- **Le mode ne règle que le répartiteur** : en mode `runpod`, un PC allumé peut toujours tirer des tâches (calcul
  gratuit) ; pour n'utiliser que RunPod, éteindre le worker du PC.
- **Entrées légères** : le plan et la transcription ne voyagent pas dans la charge utile (limite de 10 Mo de
  `/run`) ; `compute` les relit dans le stockage. Les réglages de cadrage, la configuration du modèle de style, le
  montage, l'encodeur et le modèle Whisper viennent du serveur (résultat indépendant de la machine).
- **Version du format** : chaque tâche porte `v = STEPS_VERSION` ; une image GPU d'une autre version refuse la tâche
  (échec réessayé) : l'image RunPod doit suivre les déploiements (procédure dans `docs/runpod.md`).
- **Reprise après la disparition du PC** : une tâche commencée par le PC est reprise à l'expiration de son bail
  (≤ 120 s) ; la règle des 60 s décide des nouveaux envois.
- **Coût des tentatives ratées** : comme aujourd'hui, seule la tentative finale est comptée par tâche ; le temps
  RunPod des tentatives réessayées apparaît dans l'écart du rapprochement.
- **Présence** : seuls les workers distants (API des workers) signalent leur présence ; le worker GPU de
  développement branché sur la base n'est pas compté par le mode hybride.
- **`CF_GPU_EUR_PER_HOUR` devient `CF_LOCAL_GPU_EUR_PER_HOUR`**, à 0 par défaut (coût électrique du PC, spec §5).
- **`clip bench`** se lance dans le conteneur `api` (il envoie le fichier dans le stockage puis crée la vidéo par
  l'API d'administration, comme un envoi du site).

---
### Tâche 1 : réglages, tables du calcul distant, coût par machine, remise en file

**Fichiers :**
- Modifier : `clipfactory/settings.py`, `clipfactory/db/models.py`, `clipfactory/costs.py`, `clipfactory/queue.py`,
  `config/costs.yaml`, `.env.example`, `tests/test_settings.py`, `tests/test_costs.py`, `tests/test_queue.py`
- Créer : `clipfactory/migrations/versions/e7a2c4f9b1d3_calcul_distant.py`

**Interfaces :**
- Produit (réglages) : `gpu_mode`, `initial_gpu_mode` (propriété), `runpod_api_key`, `runpod_endpoint_id`,
  `runpod_api_url`, `runpod_rest_url`, `runpod_max_inflight`, `runpod_execution_timeout_s`, `runpod_eur_per_second`,
  `local_gpu_eur_per_hour` (remplace `gpu_eur_per_hour`), `dispatch_interval_s`, `worker_token_local`,
  `worker_token_runpod`, `remote_lease_s`, `worker_remote`, `worker_token`, `worker_name`, `models_dir`,
  `models_path` (propriété) ; `production_problems()` exige RunPod (modes runpod/hybride) et un jeton du PC de 32
  caractères (modes local/hybride).
- Produit (tables) : `AppSetting(key, value, updated_at)`, `GpuWorker(name, kind, last_seen_at)`,
  `GpuJob(task_id, attempts, kind, runpod_id, submitted_at)`, `RunpodBillingDay(day, amount_usd, amount_eur,
  billed_ms, fetched_at)`, colonne `UsageCost.billed_ms`.
- Produit : `costs.gpu_cost(kind, duration_ms, worker, billed_ms) -> float`, `costs.record_usage(s, task,
  duration_ms, *, worker="local", billed_ms=None)` ; `costs.WORKER` disparaît.
- Produit : `queue.release(s, task)` (retour en file sans compter de tentative).

- [ ] **Étape 1 : tests (ils échouent)**

`tests/test_settings.py` :

1. Dans `test_defaults`, remplacer `assert s.site_url == "http://localhost:3010" and s.gpu_eur_per_hour == 0.64` par

```python
    assert s.site_url == "http://localhost:3010"
```

2. Dans le dictionnaire `PROD`, ajouter après `"ANTHROPIC_API_KEY": …` :

```python
    "CF_RUNPOD_API_KEY": "rpa_SECRETVALUE7",
    "CF_RUNPOD_ENDPOINT_ID": "clipygpu123",
```

3. Dans la liste paramétrée de `test_prod_refuses_missing_secrets_without_leaking_values`, ajouter
`("CF_RUNPOD_API_KEY", "CF_RUNPOD_API_KEY"),` et `("CF_RUNPOD_ENDPOINT_ID", "CF_RUNPOD_ENDPOINT_ID"),`.

4. Ajouter à la fin du fichier :

```python
def test_gpu_settings_defaults(monkeypatch):
    for k in ("CF_ENV", "CF_GPU_MODE", "CF_MODELS_DIR"):
        monkeypatch.delenv(k, raising=False)
    s = Settings(_env_file=None)
    assert s.gpu_mode is None and s.initial_gpu_mode == "local"
    assert Settings(_env_file=None, env="prod").initial_gpu_mode == "runpod"
    assert Settings(_env_file=None, env="prod", gpu_mode="hybride").initial_gpu_mode == "hybride"
    assert (s.runpod_max_inflight, s.runpod_execution_timeout_s, s.remote_lease_s, s.dispatch_interval_s) == \
        (3, 1800, 120, 5.0)
    assert s.runpod_eur_per_second == 0.000165 and s.local_gpu_eur_per_hour == 0.0
    assert s.runpod_api_url == "https://api.runpod.ai/v2" and s.runpod_rest_url == "https://rest.runpod.io/v1"
    assert (s.worker_remote, s.worker_token, s.worker_token_local, s.worker_token_runpod) == (False, "", "", "")
    assert s.models_path == s.data_dir / "models"
    assert Settings(_env_file=None, models_dir="/runpod-volume/models").models_path == Path("/runpod-volume/models")


def test_prod_local_mode_needs_a_long_worker_token(prod_env, monkeypatch):
    monkeypatch.setenv("CF_GPU_MODE", "local")
    monkeypatch.delenv("CF_RUNPOD_API_KEY")              # inutile en mode local
    monkeypatch.setenv("CF_WORKER_TOKEN_LOCAL", "jeton-court")
    get_settings.cache_clear()
    with pytest.raises(MissingProductionSettings, match="CF_WORKER_TOKEN_LOCAL") as e:
        get_settings()
    assert "CF_RUNPOD_API_KEY" not in str(e.value) and "jeton-court" not in str(e.value)
    monkeypatch.setenv("CF_WORKER_TOKEN_LOCAL", "t" * 40)
    get_settings.cache_clear()
    assert get_settings().production_problems() == []


def test_prod_short_runpod_worker_token_is_refused(prod_env, monkeypatch):
    monkeypatch.setenv("CF_WORKER_TOKEN_RUNPOD", "court")
    get_settings.cache_clear()
    with pytest.raises(MissingProductionSettings, match="CF_WORKER_TOKEN_RUNPOD"):
        get_settings()
```

`tests/test_costs.py` :

1. Dans `test_gpu_task_gets_gpu_cost_and_owner`, ajouter `monkeypatch` aux paramètres et, en première ligne du
corps :

```python
    monkeypatch.setenv("CF_LOCAL_GPU_EUR_PER_HOUR", "0.64")    # tarif du PC réglé (0 par défaut)
    get_settings.cache_clear()
```

2. Ajouter à la fin :

```python
def test_pc_gpu_is_free_by_default(session, video, rates, monkeypatch):
    monkeypatch.delenv("CF_LOCAL_GPU_EUR_PER_HOUR", raising=False)
    get_settings.cache_clear()
    row = costs.record_usage(session, enqueue(session, TaskKind.TRANSCRIBE, video_id=video.id), 3_600_000)
    assert (row.worker, row.gpu_eur, row.billed_ms) == ("local", 0.0, None)


def test_runpod_cost_is_billed_time_times_rate(session, video, rates):
    t = enqueue(session, TaskKind.RENDER, video_id=video.id)
    row = costs.record_usage(session, t, 95_000, worker="runpod", billed_ms=60_000)   # 35 s d'attente non facturées
    assert (row.worker, row.billed_ms, row.duration_ms) == ("runpod", 60_000, 95_000)
    assert row.gpu_eur == pytest.approx(60 * 0.000165)


def test_gpu_cost_rules(rates):
    assert costs.gpu_cost("select", 60_000, "runpod", 60_000) == 0.0        # étape du worker io
    assert costs.gpu_cost("qa", 60_000, "runpod", None) == 0.0              # temps facturé inconnu
    assert costs.gpu_cost("qa", 60_000, "local", None) == 0.0
```

`tests/test_queue.py`, ajouter `release` à l'import depuis `clipfactory.queue`, puis à la fin :

```python
def test_release_puts_back_without_counting_an_attempt(session, video):
    enqueue(session, TaskKind.RENDER, video_id=video.id)
    session.commit()
    t = claim(session, {TaskKind.RENDER}, 600)
    release(session, t)
    session.commit()
    assert (t.state, t.attempts, t.lease_until) == (TaskState.PENDING, 0, None)
    assert claim(session, {TaskKind.RENDER}, 600).attempts == 1
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_settings.py tests/test_costs.py tests/test_queue.py` — attendu :
échecs sur les nouveaux tests (`initial_gpu_mode`, `gpu_cost`, `release` absents).

- [ ] **Étape 3 : réglages** — dans `clipfactory/settings.py`, remplacer la ligne

```python
    gpu_eur_per_hour: float = 0.64            # coût GPU estimé (≈ L4 RunPod), remplacé par le coût réel en D2
```

par

```python
    # calcul GPU (spec D2) : mode initial, puis `clip gpu mode` (stocké en base) ; vide = runpod en prod, local ailleurs
    gpu_mode: Literal["runpod", "local", "hybride"] | None = None
    runpod_api_key: str = ""                  # VPS seulement : répartiteur et `clip runpod check`
    runpod_endpoint_id: str = ""
    runpod_api_url: str = "https://api.runpod.ai/v2"
    runpod_rest_url: str = "https://rest.runpod.io/v1"
    runpod_max_inflight: int = 3              # tâches envoyées à RunPod en même temps, au plus
    runpod_execution_timeout_s: int = 1800    # 30 min par tâche
    runpod_eur_per_second: float = 0.000165   # L4 ≈ 0,69 $/h × 0,86 ; coût = executionTime RunPod × ce tarif
    local_gpu_eur_per_hour: float = 0.0       # PC de l'utilisateur : électricité, comptée nulle par défaut
    dispatch_interval_s: float = 5.0          # un tour du répartiteur RunPod
    # jetons des workers distants, côté serveur : un par type de machine ; vides = /workers/* fermé
    worker_token_local: str = ""
    worker_token_runpod: str = ""
    remote_lease_s: int = 120                 # bail d'une tâche d'un worker distant (signe de vie toutes les 20 s)
    # worker GPU distant (PC, RunPod) : aucune base ; API par CF_API_URL et jeton CF_WORKER_TOKEN, fichiers par R2
    worker_remote: bool = False
    worker_token: str = ""
    worker_name: str = ""                     # nom affiché par `clip gpu status` (défaut : nom de la machine)
    models_dir: Path | None = None            # modèles de détection ; défaut data_dir/models (RunPod : volume réseau)
```

Après la propriété `secure_cookie`, ajouter :

```python
    @property
    def initial_gpu_mode(self) -> str:
        """Mode GPU tant que `clip gpu mode` n'a rien enregistré en base."""
        return self.gpu_mode or ("runpod" if self.env == "prod" else "local")

    @property
    def models_path(self) -> Path:
        return self.models_dir or self.data_dir / "models"
```

Dans `production_problems`, juste avant `return bad`, ajouter :

```python
        mode = self.initial_gpu_mode
        if mode in ("runpod", "hybride"):
            if not self.runpod_api_key:
                bad.append("CF_RUNPOD_API_KEY (calcul GPU sur RunPod)")
            if not self.runpod_endpoint_id:
                bad.append("CF_RUNPOD_ENDPOINT_ID (calcul GPU sur RunPod)")
        if (mode in ("local", "hybride") or self.worker_token_local) and len(self.worker_token_local) < 32:
            bad.append("CF_WORKER_TOKEN_LOCAL (32 caractères minimum : worker GPU du PC)")
        if self.worker_token_runpod and len(self.worker_token_runpod) < 32:
            bad.append("CF_WORKER_TOKEN_RUNPOD (32 caractères minimum)")
```

- [ ] **Étape 4 : tables** — dans `clipfactory/db/models.py` :

1. Imports : `from datetime import date, datetime` et ajouter `Date` à l'import `from sqlalchemy import …`.
2. Dans `UsageCost`, après la ligne `gpu_eur: …`, ajouter :

```python
    billed_ms: Mapped[int | None]   # RunPod : executionTime facturé (ms) ; None sur le PC
```

et remplacer la docstring de `UsageCost` par `"""Coût d'une tâche terminée (durée, GPU réel ou estimé, cerveau).
Sans clés étrangères : historique conservé."""`.

3. À la fin du fichier :

```python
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
```

- [ ] **Étape 5 : migration** — `clipfactory/migrations/versions/e7a2c4f9b1d3_calcul_distant.py` :

```python
"""calcul distant : mode GPU, workers vus, tâches envoyées à RunPod, facture RunPod par jour, temps facturé

Revision ID: e7a2c4f9b1d3
Revises: d6f1a3c8e2b7
"""
import sqlalchemy as sa
from alembic import op

revision = 'e7a2c4f9b1d3'
down_revision = 'd6f1a3c8e2b7'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('usage_cost', sa.Column('billed_ms', sa.Integer(), nullable=True))
    op.create_table(
        'app_setting',
        sa.Column('key', sa.String(length=50), nullable=False),
        sa.Column('value', sa.Text(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.PrimaryKeyConstraint('key'),
    )
    op.create_table(
        'gpu_worker',
        sa.Column('name', sa.String(length=40), nullable=False),
        sa.Column('kind', sa.String(length=10), nullable=False),
        sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('name'),
    )
    op.create_table(
        'gpu_job',
        sa.Column('task_id', sa.Integer(), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(length=20), nullable=False),
        sa.Column('runpod_id', sa.String(length=100), nullable=False),
        sa.Column('submitted_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['task_id'], ['task.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('task_id'),
    )
    op.create_table(
        'runpod_billing_day',
        sa.Column('day', sa.Date(), nullable=False),
        sa.Column('amount_usd', sa.Float(), nullable=False),
        sa.Column('amount_eur', sa.Float(), nullable=False),
        sa.Column('billed_ms', sa.BigInteger(), nullable=False),
        sa.Column('fetched_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('day'),
    )


def downgrade() -> None:
    op.drop_table('runpod_billing_day')
    op.drop_table('gpu_job')
    op.drop_table('gpu_worker')
    op.drop_table('app_setting')
    op.drop_column('usage_cost', 'billed_ms')
```

- [ ] **Étape 6 : coût par machine** — dans `clipfactory/costs.py` :

1. Docstring du module :

```python
"""Coût de chaque tâche terminée : durée, GPU (RunPod : temps facturé × CF_RUNPOD_EUR_PER_SECOND ; PC :
durée × CF_LOCAL_GPU_EUR_PER_HOUR, 0 par défaut), cerveau (jetons × tarifs de config/costs.yaml). Une ligne
usage_cost par tâche, écrite dans la transaction qui la termine."""
```

2. Supprimer la ligne `WORKER = "local"   # machine qui a exécuté la tâche ; RunPod en D2`.
3. Avant `record_usage`, ajouter :

```python
def gpu_cost(kind: str, duration_ms: int, worker: str, billed_ms: int | None) -> float:
    """Coût GPU d'une tâche : RunPod = temps facturé (executionTime) × tarif à la seconde ; PC = durée × tarif à
    l'heure (électricité) ; étapes du worker io : 0."""
    if TaskKind(kind) not in GPU_KINDS:
        return 0.0
    settings = get_settings()
    if worker == "runpod":
        return (billed_ms or 0) / 1000 * settings.runpod_eur_per_second
    return duration_ms / 3_600_000 * settings.local_gpu_eur_per_hour
```

4. Remplacer la signature et le corps de `record_usage` par :

```python
def record_usage(s: Session, task: Task, duration_ms: int, *, worker: str = "local",
                 billed_ms: int | None = None) -> UsageCost:
    settings = get_settings()
    costs = load_costs(settings.config_dir)
    video_id = task.video_id
    if video_id is None and task.clip_id is not None:
        clip = s.get(Clip, task.clip_id)
        video_id = clip.video_id if clip is not None else None
    video = s.get(Video, video_id) if video_id is not None else None
    calls = s.scalars(select(BrainCall).where(BrainCall.task_id == task.id)).all()
    row = UsageCost(
        task_id=task.id, user_id=video.owner_id if video is not None else None, video_id=video_id,
        clip_id=task.clip_id, kind=task.kind, duration_ms=duration_ms, worker=worker, billed_ms=billed_ms,
        gpu_eur=gpu_cost(task.kind, duration_ms, worker, billed_ms),
        brain_model=Counter(c.model for c in calls).most_common(1)[0][0] if calls else None,
        brain_input_tokens=sum(c.input_tokens or 0 for c in calls),
        brain_output_tokens=sum(c.output_tokens or 0 for c in calls),
        brain_eur=sum(brain_eur(costs, c.model, c.input_tokens, c.output_tokens) for c in calls))
    s.add(row)
    s.flush()
    return row
```

5. `config/costs.yaml`, troisième ligne de commentaire, remplacer par :
`# Coût GPU : RunPod = temps facturé × CF_RUNPOD_EUR_PER_SECOND ; PC = CF_LOCAL_GPU_EUR_PER_HOUR (0 par défaut).`
6. `.env.example` : remplacer les deux lignes `# Coût GPU estimé …` et `CF_GPU_EUR_PER_HOUR=0.64` par

```
# Coût du GPU du PC par heure de tâche (électricité ; 0 par défaut), pour `clip usage`
CF_LOCAL_GPU_EUR_PER_HOUR=0
# Calcul GPU (docs/runpod.md) : local (worker-gpu de Compose, défaut hors prod) | runpod | hybride
CF_GPU_MODE=local
```

- [ ] **Étape 7 : remise en file** — dans `clipfactory/queue.py`, après `wait_quota` :

```python
def release(s: Session, task: Task) -> None:
    """Rend une tâche réservée à la file sans compter de tentative (machine distante injoignable à l'envoi)."""
    task.state = TaskState.PENDING.value
    task.lease_until = None
    task.attempts = max(0, task.attempts - 1)
```

- [ ] **Étape 8 : lancer les tests**

```bash
docker compose run --rm test pytest -q tests/test_settings.py tests/test_costs.py tests/test_queue.py \
  tests/test_worker.py tests/db/test_migrations.py tests/test_usage.py
```

Attendu : tout passe (dont `test_migrations_match_models` : migration = modèles). `grep -rn "gpu_eur_per_hour\|
costs.WORKER" clipfactory tests` ne renvoie rien.

- [ ] **Étape 9 : commit**

```bash
git add clipfactory/settings.py clipfactory/db/models.py clipfactory/costs.py clipfactory/queue.py \
  clipfactory/migrations/versions/e7a2c4f9b1d3_calcul_distant.py config/costs.yaml .env.example \
  tests/test_settings.py tests/test_costs.py tests/test_queue.py
git commit -m "feat(gpu): réglages et tables du calcul distant, coût réel par machine"
```

---
### Tâche 2 : étapes GPU en trois temps — `steps.py`, transcription, ajustement

**Fichiers :**
- Créer : `clipfactory/pipeline/steps.py`, `tests/pipeline/test_steps.py`
- Modifier : `clipfactory/pipeline/transcribe.py`, `clipfactory/pipeline/refine.py`

**Interfaces :**
- Produit (`clipfactory.pipeline.steps`) : `STEPS_VERSION = 1`, `STEP_MODULES: dict[TaskKind, str]` (les cinq
  étapes GPU), `Step(build_inputs, compute, apply_result)`, `step(kind) -> Step` (import paresseux, en cache),
  `roundtrip(data) -> dict` (copie JSON), `run_local(s, task, build_inputs, compute, apply_result,
  **compute_kwargs)`, `compute_job(kind, inputs, task_id) -> dict` (dossier de travail jetable, sans base).
- Contrat de chaque module d'étape : `build_inputs(s, task) -> dict` (JSON, lève `PermanentError` si la tâche est
  impossible), `compute(inputs, ws) -> dict` (aucune session, aucune requête SQL ; lit et écrit le stockage),
  `apply_result(s, task, result) -> None` (écrit seulement les colonnes que l'étape écrivait), et le handler
  historique (`transcribe(s, task)`, `refine(s, task)`…) = `run_local(…)` : signature inchangée pour le registre,
  le worker local et les tests.
- Produit : `transcribe.build_inputs/compute/apply_result` — entrées `{video_id, whisper_model}`, résultat
  `{language}` (la transcription est écrite dans le stockage par `compute`) ; `refine.build_inputs/compute/
  apply_result` — entrées `{video_id, fps, duration_s, moment_start_s, moment_end_s}`, résultat `{start_s, end_s}`
  ou `{}` (bornes d'origine gardées).

- [ ] **Étape 1 : tests (ils échouent)** — `tests/pipeline/test_steps.py` :

```python
"""Étapes GPU en trois temps : registre, copie JSON des entrées et résultats, calcul dans un dossier jetable."""
import numpy as np
import pytest

from clipfactory.db.models import GPU_KINDS, TaskKind
from clipfactory.pipeline import steps
from clipfactory.settings import get_settings


def test_every_gpu_kind_has_its_three_parts():
    assert set(steps.STEP_MODULES) == GPU_KINDS
    for kind in GPU_KINDS:
        st = steps.step(kind)
        assert callable(st.build_inputs) and callable(st.compute) and callable(st.apply_result)
    assert steps.step("refine") is steps.step(TaskKind.REFINE)        # même cache, nom ou type
    assert steps.STEPS_VERSION == 1


def test_roundtrip_is_a_json_copy():
    data = {"t": (1.5, 2), "x": 0.1 + 0.2, "s": "é"}
    out = steps.roundtrip(data)
    assert out == {"t": [1.5, 2], "x": 0.1 + 0.2, "s": "é"} and out is not data   # flottants exacts
    with pytest.raises(TypeError):
        steps.roundtrip({"v": np.float32(1.0)})                         # valeur qu'aucun JSON ne transporte


def test_run_local_passes_json_copies_through_a_workspace(store, session, video):
    from clipfactory.queue import enqueue
    seen = {}

    def build_inputs(s, task):
        return {"bornes": (1.0, 2.0), "task": task.id}

    def compute(inputs, ws, factor=1):
        seen["inputs"], seen["dir"] = inputs, ws.dir
        assert ws.dir.is_dir()
        return {"value": inputs["bornes"][1] * factor}

    def apply_result(s, task, result):
        seen["result"] = result

    task = enqueue(session, TaskKind.REFINE, video_id=video.id)
    steps.run_local(session, task, build_inputs, compute, apply_result, factor=3)
    assert seen["inputs"] == {"bornes": [1.0, 2.0], "task": task.id}    # tuple → liste, comme par l'API
    assert seen["result"] == {"value": 6.0}
    assert not seen["dir"].exists()                                      # dossier de travail supprimé


def test_compute_job_needs_no_database(store, monkeypatch):
    fake = steps.Step(lambda s, t: {}, lambda inputs, ws: {"dir": str(ws.dir), "x": inputs["x"]},
                      lambda s, t, r: None)
    monkeypatch.setattr(steps, "step", lambda kind: fake)
    out = steps.compute_job("render", {"x": 4}, task_id=77)
    assert out["x"] == 4 and out["dir"].startswith(str(get_settings().work_dir / "77-"))
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/pipeline/test_steps.py` — attendu : `ModuleNotFoundError`
(`clipfactory.pipeline.steps`).

- [ ] **Étape 3 : `clipfactory/pipeline/steps.py`**

```python
"""Étapes GPU en trois temps (spec D2 §2) : entrées lues en base par le serveur (`build_inputs`), calcul sans base sur
un worker GPU (`compute`, fichiers par le stockage), application du résultat en base par le serveur (`apply_result`).

Entrées et résultats sont des JSON : le worker local les fait passer par json (`run_local`) pour se comporter
exactement comme un worker distant (PC par l'API des workers, RunPod par le répartiteur). STEPS_VERSION change
quand la forme des entrées ou des résultats change : l'image GPU doit alors être mise à jour.
"""
import importlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from types import SimpleNamespace

from sqlalchemy.orm import Session

from clipfactory.db.models import Task, TaskKind
from clipfactory.workspace import workspace

STEPS_VERSION = 1

STEP_MODULES: dict[TaskKind, str] = {
    TaskKind.TRANSCRIBE: "clipfactory.pipeline.transcribe",
    TaskKind.REFINE: "clipfactory.pipeline.refine",
    TaskKind.ANALYZE: "clipfactory.pipeline.analyze.handler",
    TaskKind.RENDER: "clipfactory.pipeline.render.handler",
    TaskKind.QA: "clipfactory.pipeline.qa",
}


@dataclass(frozen=True)
class Step:
    build_inputs: Callable[[Session, Task], dict]
    compute: Callable[..., dict]
    apply_result: Callable[[Session, Task, dict], None]


@cache
def step(kind: TaskKind | str) -> Step:
    module = importlib.import_module(STEP_MODULES[TaskKind(kind)])
    return Step(module.build_inputs, module.compute, module.apply_result)


def roundtrip(data: dict) -> dict:
    """Copie JSON de ce qui traverse l'API ou RunPod ; échoue tôt sur une valeur non sérialisable."""
    return json.loads(json.dumps(data, ensure_ascii=False))


def run_local(s: Session, task: Task, build_inputs: Callable, compute: Callable, apply_result: Callable,
              **compute_kwargs) -> None:
    """Les trois temps à la suite, dans le worker branché sur la base (développement, tests)."""
    inputs = roundtrip(build_inputs(s, task))
    with workspace(task) as ws:
        result = roundtrip(compute(inputs, ws, **compute_kwargs))
    apply_result(s, task, result)


def compute_job(kind: TaskKind | str, inputs: dict, task_id: int) -> dict:
    """Calcul d'une tâche sur un worker distant : dossier de travail jetable, aucune base."""
    with workspace(SimpleNamespace(id=task_id)) as ws:
        return step(kind).compute(inputs, ws)
```

- [ ] **Étape 4 : transcription** — remplacer tout `clipfactory/pipeline/transcribe.py` par :

```python
"""Étape transcribe : Whisper sur GPU, langue détectée, horodatage par mot (trois temps : voir steps.py)."""
import json
from functools import lru_cache

from sqlalchemy.orm import Session

from clipfactory.db.models import Task, Video
from clipfactory.media import read_audio
from clipfactory.pipeline.steps import run_local
from clipfactory.pipeline.words import merge_fragments
from clipfactory.settings import get_settings
from clipfactory.storage import put_json, source_key, transcript_key
from clipfactory.workspace import Workspace


@lru_cache(maxsize=1)
def whisper_model(name: str):
    from faster_whisper import WhisperModel
    return WhisperModel(name, device="cuda", compute_type="float16")


def build_inputs(s: Session, task: Task) -> dict:
    return {"video_id": task.video_id, "whisper_model": get_settings().whisper_model}


def compute(inputs: dict, ws: Workspace) -> dict:
    video_id = inputs["video_id"]
    # l'audio est décodé par ffmpeg : l'API fichier de faster-whisper casse avec la version de PyAV installée
    audio = read_audio(ws.fetch(source_key(video_id)))
    segments, info = whisper_model(inputs["whisper_model"]).transcribe(
        audio, language=None, word_timestamps=True, beam_size=5,
        vad_filter=True, vad_parameters={"min_silence_duration_ms": 300})
    segs, raw = [], []
    for seg in segments:
        segs.append({"start": seg.start, "end": seg.end, "text": seg.text.strip()})
        raw += [{"w": w.word, "s": w.start, "e": w.end, "p": round(w.probability, 3)} for w in seg.words or []]
    data = {"language": info.language, "duration": info.duration, "segments": segs, "words": merge_fragments(raw)}
    put_json(transcript_key(video_id), json.dumps(data, ensure_ascii=False))
    return {"language": info.language}


def apply_result(s: Session, task: Task, result: dict) -> None:
    s.get(Video, task.video_id).language = result["language"]


def transcribe(s: Session, task: Task) -> None:
    run_local(s, task, build_inputs, compute, apply_result)
```

- [ ] **Étape 5 : ajustement** — dans `clipfactory/pipeline/refine.py` :

1. Imports : remplacer `from clipfactory.workspace import workspace` par `from clipfactory.workspace import
   Workspace` et ajouter `from clipfactory.pipeline.steps import run_local`.
2. Remplacer la fonction `refine` entière par :

```python
def build_inputs(s: Session, task: Task) -> dict:
    clip = s.get(Clip, task.clip_id)
    video = clip.video
    # bornes du moment (cerveau, alignées sur les mots), pas celles du clip : relancer refine ne dérive pas
    return {"video_id": video.id, "fps": video.fps, "duration_s": video.duration_s,
            "moment_start_s": clip.moment.start_s, "moment_end_s": clip.moment.end_s}


def compute(inputs: dict, ws: Workspace) -> dict:
    video_id = inputs["video_id"]
    words = read_transcript(video_id)["words"]
    if not words:
        raise PermanentError("transcription sans mot : ajustement impossible")
    if inputs["fps"] is None or inputs["duration_s"] is None:
        raise PermanentError("fps ou durée de la vidéo inconnus : ajustement impossible")
    fps = inputs["fps"]
    i0 = min(range(len(words)), key=lambda i: abs(words[i]["s"] - inputs["moment_start_s"]))
    i1 = max(i0, min(range(len(words)), key=lambda i: abs(words[i]["e"] - inputs["moment_end_s"])))
    (a0, a1), (b0, b1) = cut_windows(words, i0, i1, inputs["duration_s"])
    src = ws.fetch(source_key(video_id))
    start = quietest_time(read_audio(src, a0, max(a0, a1) + 0.05, SR), SR, a0, a0, a1, fps,
                          fallback=math.floor(words[i0]["s"] * fps) / fps)
    end = quietest_time(read_audio(src, b0, max(b0, b1) + 0.05, SR), SR, b0, b0, b1, fps,
                        fallback=math.ceil(words[i1]["e"] * fps) / fps)
    return {"start_s": start, "end_s": end} if end > start else {}   # sinon on garde les bornes d'origine


def apply_result(s: Session, task: Task, result: dict) -> None:
    if result:
        clip = s.get(Clip, task.clip_id)
        clip.start_s, clip.end_s = result["start_s"], result["end_s"]


def refine(s: Session, task: Task) -> None:
    run_local(s, task, build_inputs, compute, apply_result)
```

- [ ] **Étape 6 : lancer les tests**

```bash
docker compose run --rm test pytest -q tests/pipeline/test_steps.py tests/pipeline/test_refine.py
docker compose --profile tools run --rm test-gpu pytest -q -m gpu tests/pipeline/test_transcribe_gpu.py
```

Attendu : tout passe, **sans modifier aucun test existant** (`git diff --stat tests/` ne montre que
`test_steps.py`).

- [ ] **Étape 7 : commit**

```bash
git add clipfactory/pipeline/steps.py clipfactory/pipeline/transcribe.py clipfactory/pipeline/refine.py \
  tests/pipeline/test_steps.py
git commit -m "refactor(pipeline): étapes GPU en entrées, calcul et application (transcription, ajustement)"
```

---

### Tâche 3 : analyse en trois temps

**Fichiers :**
- Modifier : `clipfactory/pipeline/analyze/handler.py`

**Interfaces :**
- Produit : `analyze.build_inputs/compute/apply_result` — entrées `{video_id, clip_id, width, height, fps, fps_str,
  start, end, cam_box, layout, framing}` (`framing` = `FramingParams` du serveur), résultat `{plan_path,
  plan_version, cam_box}` ; `apply_result` n'écrit `video.cam_box` que s'il est encore `None` (une correction à la
  main faite pendant le calcul est gardée).
- Produit : `find_cam_box(cam_box, layout, source, start, end, src_w, src_h, models_dir) -> list[int] | None`
  (valeur à mémoriser) ; `video_cam_box(video, …)` garde sa signature et son comportement (tests existants).
- Modèles de détection : `get_settings().models_path` (côté worker : `CF_MODELS_DIR`, volume réseau sur RunPod).

- [ ] **Étape 1 : vérifier la référence avant de toucher au code**

```bash
docker compose run --rm test pytest -q tests/pipeline/analyze
```

Attendu : vert (dont `test_analyze_rejects_missing_video_metadata`, `test_video_cam_box_*`). Ces tests sont la
référence : ils ne changent pas.

- [ ] **Étape 2 : code** — dans `clipfactory/pipeline/analyze/handler.py` :

1. Imports : remplacer `from clipfactory.workspace import workspace` par `from clipfactory.workspace import
   Workspace`, garder `from clipfactory.config import FramingParams, load_framing` et ajouter `from clipfactory.pipeline.steps import run_local`.
2. Remplacer `video_cam_box` et `analyze` par :

```python
def find_cam_box(cam_box: list[int] | None, layout: str | None, source: Path, start: float, end: float,
                 src_w: int, src_h: int, models_dir: Path) -> list[int] | None:
    """Valeur de `video.cam_box` après l'analyse de ce clip : None = pas encore cherchée, [x, y, w, h] = webcam
    (détectée ou corrigée à la main), [] = pas de webcam (détection sans résultat ou forcé à la main). Cherchée une
    seule fois, sur la plage du premier clip analysé, si le modèle du profil est camsplit : le résultat, même
    négatif, vaut pour tous les clips de la vidéo."""
    if cam_box is None and layout == "camsplit":
        return detect_cam_box(source, start, end, src_w, src_h, models_dir) or []
    return cam_box


def video_cam_box(video: Video, source: Path, start: float, end: float, models_dir: Path) -> list[int] | None:
    """Webcam de la vidéo pour la mise en page camsplit, mémorisée dans `video.cam_box` ; None si aucune (le rendu
    reprend alors la mise en page automatique et le contrôle qualité le signale)."""
    video.cam_box = find_cam_box(video.cam_box, video.profile.template.config.get("layout"), source, start, end,
                                 video.width, video.height, models_dir)
    return video.cam_box or None


def build_inputs(s: Session, task: Task) -> dict:
    clip = s.get(Clip, task.clip_id)
    video = clip.video
    if None in (video.width, video.height, video.fps, video.fps_str):
        raise PermanentError("métadonnées vidéo manquantes")
    montage, _ = get_montage(s, clip.id)
    start, end = plan_range(clip.start_s, clip.end_s, montage)
    return {"video_id": video.id, "clip_id": clip.id, "width": video.width, "height": video.height,
            "fps": video.fps, "fps_str": video.fps_str, "start": start, "end": end, "cam_box": video.cam_box,
            "layout": video.profile.template.config.get("layout"),
            "framing": load_framing(get_settings().config_dir).model_dump()}


def compute(inputs: dict, ws: Workspace) -> dict:
    video_id, clip_id = inputs["video_id"], inputs["clip_id"]
    width, height, start, end = inputs["width"], inputs["height"], inputs["start"], inputs["end"]
    p = FramingParams(**inputs["framing"])
    aw, ah = analysis_size(width, height, max(p.analysis_w, p.analysis_h))
    models_dir = get_settings().models_path
    src = ws.fetch(source_key(video_id))
    frames = read_frames(src, start, end, aw, ah, inputs["fps_str"])
    if len(frames) == 0:
        raise PermanentError("aucune image dans la plage du clip")
    detector = _detector(models_dir)
    dets = detector.detect(frames)
    speakers = video_speakers(video_id, src, detector, aw, ah, p)
    cam_box = find_cam_box(inputs["cam_box"], inputs["layout"], src, start, end, width, height, models_dir)
    plan = build_plan(frames, dets, detect_shots(frames), _ocr(), p, src_w=width, src_h=height,
                      fps=inputs["fps"], fps_str=inputs["fps_str"], start=start, end=end, speakers=speakers,
                      cam_box=cam_box or None)
    key = plan_key(video_id, clip_id)
    put_json(key, plan.model_dump_json())
    return {"plan_path": key, "plan_version": PLAN_VERSION, "cam_box": cam_box}


def apply_result(s: Session, task: Task, result: dict) -> None:
    clip = s.get(Clip, task.clip_id)
    clip.plan_path, clip.plan_version = result["plan_path"], result["plan_version"]
    if clip.video.cam_box is None:          # une correction à la main pendant le calcul l'emporte
        clip.video.cam_box = result["cam_box"]


def analyze(s: Session, task: Task) -> None:
    run_local(s, task, build_inputs, compute, apply_result)
```

3. Remplacer la ligne de docstring du module par `"""Étape analyze : coupes, détections, suivi, cadrage et textes
   incrustés, sur la plage du clip uniquement (trois temps : voir steps.py)."""`.

- [ ] **Étape 3 : lancer les tests**

```bash
docker compose run --rm test pytest -q tests/pipeline/analyze
docker compose --profile tools run --rm test-gpu pytest -q -m gpu tests/pipeline/analyze tests/reference
```

Attendu : tout passe sans modifier de test (`git diff --stat tests/` vide). Vérifier que la tâche 4 reste à faire
avant le bout en bout GPU (rendu et contrôle qualité).

- [ ] **Étape 4 : commit**

```bash
git add clipfactory/pipeline/analyze/handler.py
git commit -m "refactor(analyse): entrées, calcul sans base et application du plan"
```

---
### Tâche 4 : rendu et contrôle qualité en trois temps (contexte de rendu sans base)

**Fichiers :**
- Modifier : `clipfactory/pipeline/render/prepare.py`, `clipfactory/pipeline/render/handler.py`,
  `clipfactory/pipeline/qa.py`, `clipfactory/storage.py`

**Interfaces :**
- Produit (`prepare.py`) : `PrepareContext` (pydantic : `video_id, clip_id, start_s, end_s, plan_path,
  template_name, template_config, title_idea, hook_keyword, cam_box, montage, stack_face_frac`),
  `context_for(s, clip, template_name, montage) -> PrepareContext` (lève `PermanentError` si le modèle est inconnu),
  `prepare_from(ctx) -> RenderInputs` (sans base : plan et transcription lus dans le stockage ; lève
  `NeedsAnalysis`) ; `prepare(s, clip, template_name, montage)` garde sa signature (aperçu de l'éditeur).
- Produit (`storage.py`) : `read_plan_key(key) -> ClipPlan | None` ; `read_plan(clip)` l'utilise.
- Produit (rendu) : entrées `{ctx, encoder, debug_videos}`, résultat `{template, key, duration_s, size_bytes}`.
- Produit (qa) : entrées `{ctx, render_path, language, fps_str, whisper_model}`, résultat `{qa_score, qa_report,
  state}` ; `compute(inputs, ws, hear=None)` ; `qa(s, task, hear=None)` inchangé.

- [ ] **Étape 1 : vérifier la référence**

```bash
docker compose run --rm test pytest -q tests/pipeline/render tests/pipeline/test_qa.py tests/api/test_editor_api.py
```

Attendu : vert. Ces tests (dont `test_preview_ass_equals_render_ass`, `test_trim_outside_analysis_is_permanent`,
`test_render_with_debug_videos`) ne changent pas.

- [ ] **Étape 2 : lecture du plan par sa clé** — dans `clipfactory/storage.py`, remplacer `read_plan` par :

```python
def read_plan_key(key: str | None):
    """Plan d'analyse (`ClipPlan`) rangé sous `key`, ou None si le clip n'a pas encore été analysé."""
    if not key:
        return None
    from clipfactory.pipeline.analyze.plan import ClipPlan
    return ClipPlan.model_validate_json(_read_cached(key))


def read_plan(clip):
    """Plan d'analyse du clip (`ClipPlan`), ou None s'il n'a pas encore été analysé."""
    return read_plan_key(clip.plan_path)
```

- [ ] **Étape 3 : contexte de rendu** — dans `clipfactory/pipeline/render/prepare.py` :

1. Imports : ajouter `from typing import Any`, `from pydantic import BaseModel`, et remplacer
   `from clipfactory.storage import read_plan, read_transcript` par
   `from clipfactory.storage import read_plan_key, read_transcript`.
2. Docstring du module : ajouter à la fin « `prepare_from` n'utilise pas la base : il tourne aussi sur les workers
   GPU distants, à partir d'un `PrepareContext` construit par le serveur. »
3. Remplacer la fonction `prepare` par :

```python
class PrepareContext(BaseModel):
    """Tout ce que la base apporte au rendu d'un clip ; le plan et la transcription sont relus dans le stockage."""
    video_id: int
    clip_id: int
    start_s: float
    end_s: float
    plan_path: str | None
    template_name: str                  # modèle effectif : celui du montage, sinon celui demandé, sinon le profil
    template_config: dict[str, Any]
    title_idea: str | None
    hook_keyword: str | None
    cam_box: list[int] | None
    montage: dict[str, Any] | None
    stack_face_frac: float


def context_for(s: Session, clip: Clip, template_name: str | None, montage: Montage | None) -> PrepareContext:
    name = montage.style.template if montage else (template_name or clip.video.profile.template.name)
    row = s.scalar(select(Template).where(Template.name == name))
    if row is None:
        raise PermanentError(f"modèle de style inconnu : {name}")
    return PrepareContext(
        video_id=clip.video_id, clip_id=clip.id, start_s=clip.start_s, end_s=clip.end_s, plan_path=clip.plan_path,
        template_name=name, template_config=row.config, title_idea=clip.moment.title_idea,
        hook_keyword=clip.hook_keyword, cam_box=clip.video.cam_box,
        montage=montage.model_dump(mode="json") if montage else None,
        stack_face_frac=load_framing(get_settings().config_dir).stack_face_frac)


def prepare_from(ctx: PrepareContext) -> RenderInputs:
    plan = read_plan_key(ctx.plan_path)
    if plan is None:
        raise NeedsAnalysis("clip pas encore analysé")
    montage = Montage.model_validate(ctx.montage) if ctx.montage is not None else None
    if montage is not None:
        if not covers(plan, montage.trim.start, montage.trim.end):
            raise NeedsAnalysis("bornes du montage hors de la plage analysée")
        plan = apply_framing(slice_plan(plan, montage.trim.start, montage.trim.end), montage.framing)
    elif plan.start < ctx.start_s - 1 / plan.fps or plan.end > ctx.end_s + 1 / plan.fps:
        # plan élargi par une analyse enchaînée puis montage effacé : l'automatique reste aux bornes du clip
        plan = slice_plan(plan, max(plan.start, ctx.start_s), min(plan.end, ctx.end_s))
    tpl = effective_template(ctx.template_config, montage)
    all_words = read_transcript(ctx.video_id)["words"]
    words = effective_words(all_words, montage, plan.start, plan.end)
    title = effective_title(ctx.title_idea, montage)
    keyword = effective_keyword(ctx.hook_keyword, montage)
    face_frac = ctx.stack_face_frac
    cam = None
    if tpl.layout == "camsplit" and ctx.cam_box:
        cs = tpl.camsplit
        cam = CamLayout(tuple(ctx.cam_box), cs.cam_h, cs.sharpen)
        # titre posé en haut de la zone jeu, par-dessus l'image (jamais de bandeau réservé)
        tpl = tpl.model_copy(update={"title_bar": tpl.title_bar.model_copy(
            update={"margin_v": cs.cam_h + cs.title_gap, "avoid_faces": False})})
    band = title_band(plan, title, tpl, face_frac)
    first_cut = plan.shots[1].a / plan.fps if len(plan.shots) > 1 else None
    ass = build_ass(words, plan.start, plan.end - plan.start, title, tpl, plan.seams(), band=band,
                    hook_keyword=keyword, first_cut=first_cut, bands=montage.bands if montage else ())
    hook = plan_hook(words, plan.start, tpl, keyword, first_cut)
    return RenderInputs(plan, words, tpl, ctx.template_name, title, keyword, band, first_cut, ass, hook, montage,
                        face_frac, cam)


def prepare(s: Session, clip: Clip, template_name: str | None, montage: Montage | None) -> RenderInputs:
    """Entrées du rendu lues en base (aperçu de l'éditeur) ; un clip pas encore analysé passe avant le modèle."""
    if not clip.plan_path:
        raise NeedsAnalysis("clip pas encore analysé")
    return prepare_from(context_for(s, clip, template_name, montage))
```

- [ ] **Étape 4 : rendu** — dans `clipfactory/pipeline/render/handler.py` :

1. Imports : remplacer `from clipfactory.pipeline.render.prepare import NeedsAnalysis, prepare` par
   `from clipfactory.pipeline.render.prepare import NeedsAnalysis, PrepareContext, context_for, prepare_from`,
   remplacer `from clipfactory.workspace import Workspace, workspace` par `from clipfactory.workspace import
   Workspace` et ajouter `from clipfactory.pipeline.steps import run_local`.
2. Remplacer la fonction `render` par :

```python
def build_inputs(s: Session, task: Task) -> dict:
    settings = get_settings()
    clip = s.get(Clip, task.clip_id)
    video = clip.video
    if video.source_expired_at is not None or not blobstore.exists(source_key(video.id)):
        raise PermanentError("vidéo source supprimée (rétention) : impossible de refaire le rendu")
    name = task.payload.get("template") or video.profile.template.name
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", name):
        raise PermanentError(f"nom de modèle de style invalide: {name}")
    if s.scalar(select(Template).where(Template.name == name)) is None:
        raise PermanentError(f"modèle de style inconnu : {name}")
    montage, _ = get_montage(s, clip.id)
    ctx = context_for(s, clip, name, montage)   # avec un montage : son modèle
    # encodeur et vidéos de debug décidés par le serveur : même rendu sur n'importe quelle machine
    return {"ctx": ctx.model_dump(mode="json"), "encoder": settings.encoder, "debug_videos": settings.debug_videos}


def compute(inputs: dict, ws: Workspace) -> dict:
    settings = get_settings()
    ctx = PrepareContext.model_validate(inputs["ctx"])
    try:
        inp = prepare_from(ctx)
    except NeedsAnalysis as e:
        raise PermanentError("bornes non analysées : relancer l'analyse") from e
    name, montage = inp.template_name, inp.montage
    plan, tpl, face_frac, band, hook = inp.plan, inp.tpl, inp.face_frac, inp.band, inp.hook
    key = render_key(ctx.video_id, ctx.clip_id, name)
    src = ws.fetch(source_key(ctx.video_id))
    broll, layers = _montage_layers(montage, _fetch_assets(ws, montage, ctx.video_id, ctx.clip_id), plan.start,
                                    plan.fps_str)
    ass_path = ws.path(f"subs-{name}.ass")
    ass_path.write_text(inp.ass, encoding="utf-8")
    sfx_path = None
    if hook and tpl.hook.sfx:
        sfx_path = ws.path(f"sfx-{name}.wav")
        write_wav(sfx_path, build_sfx(plan.end - plan.start, hook.switches, hook.end, tpl.hook,
                                      settings.assets_dir / "sfx", seed=int(round(plan.start * 1000))))
    dst = ws.path(f"{name}.mp4")
    dbg = ws.path(f"debug-{name}.mp4") if inputs["debug_videos"] else None
    render_clip(src, plan, ass_path, dst, inputs["encoder"], face_frac, grade=tpl.grade, band=band,
                debug_dst=dbg, title_zone=title_zone(inp.title, tpl, band),
                sfx_path=sfx_path, broll=broll, audio_layers=layers,
                voice_volume=montage.voice_volume if montage else 1.0, cam=inp.cam)
    duration, size = probe(dst).duration, dst.stat().st_size
    ws.publish(dst, key, "video/mp4")
    ws.publish(ass_path, subs_key(ctx.video_id, ctx.clip_id, name), "text/plain")
    if dbg is not None and dbg.exists():
        ws.publish(dbg, debug_key(ctx.video_id, ctx.clip_id, name), "video/mp4")
    return {"template": name, "key": key, "duration_s": duration, "size_bytes": size}


def apply_result(s: Session, task: Task, result: dict) -> None:
    tpl_row = s.scalar(select(Template).where(Template.name == result["template"]))
    if tpl_row is None:
        raise PermanentError(f"modèle de style inconnu : {result['template']}")
    row = s.scalar(select(Render).where(Render.clip_id == task.clip_id, Render.template_id == tpl_row.id))
    row = row or Render(clip_id=task.clip_id, template_id=tpl_row.id)
    row.path, row.duration_s, row.size_bytes, row.created_at = (result["key"], result["duration_s"],
                                                                result["size_bytes"], utcnow())
    s.add(row)
    s.flush()


def render(s: Session, task: Task) -> None:
    run_local(s, task, build_inputs, compute, apply_result)
```

3. Supprimer l'import devenu inutile `from clipfactory.montage.model import Montage` **seulement** s'il n'est plus
   utilisé (il l'est encore par les annotations de `_fetch_assets` et `_montage_layers` : le garder).

- [ ] **Étape 5 : contrôle qualité** — dans `clipfactory/pipeline/qa.py` :

1. Imports : remplacer `from clipfactory.pipeline.render.prepare import NeedsAnalysis, prepare` par
   `from clipfactory.pipeline.render.prepare import NeedsAnalysis, PrepareContext, context_for, prepare_from`,
   remplacer `from clipfactory.workspace import workspace` par `from clipfactory.workspace import Workspace`,
   ajouter `from clipfactory.pipeline.steps import run_local` ; l'import `from clipfactory.montage.store import
   get_montage` reste.
2. Remplacer `_whisper_hear` et `qa` par :

```python
def _whisper_hear(audio: np.ndarray, language: str | None, model: str | None = None) -> list[str]:
    from clipfactory.pipeline.transcribe import whisper_model
    segments, _ = whisper_model(model or get_settings().whisper_model).transcribe(audio, language=language,
                                                                                 word_timestamps=True)
    return [w.word for seg in segments for w in seg.words or []]


def build_inputs(s: Session, task: Task) -> dict:
    clip = s.get(Clip, task.clip_id)
    video = clip.video
    montage, _ = get_montage(s, clip.id)
    if not clip.plan_path:
        raise PermanentError("bornes non analysées : relancer l'analyse")
    # sans montage : modèle du profil ; avec : modèle, mots et titre effectifs du montage
    ctx = context_for(s, clip, None, montage)
    tpl_row = s.scalar(select(Template).where(Template.name == ctx.template_name))
    render_row = s.scalar(select(Render).where(Render.clip_id == clip.id, Render.template_id == tpl_row.id))
    if render_row is None:
        raise PermanentError("aucun rendu du modèle du clip à contrôler")
    return {"ctx": ctx.model_dump(mode="json"), "render_path": render_row.path, "language": video.language,
            "fps_str": video.fps_str, "whisper_model": get_settings().whisper_model}


def compute(inputs: dict, ws: Workspace, hear: Hear | None = None) -> dict:
    model = inputs["whisper_model"]
    hear = hear or (lambda audio, language: _whisper_hear(audio, language, model))
    ctx = PrepareContext.model_validate(inputs["ctx"])
    try:
        inp = prepare_from(ctx)
    except NeedsAnalysis as e:
        raise PermanentError("bornes non analysées : relancer l'analyse") from e
    montage = inp.montage
    start, end = (montage.trim.start, montage.trim.end) if montage else (ctx.start_s, ctx.end_s)
    try:
        out = ws.fetch(inputs["render_path"])
    except blobstore.StorageNotFound as e:
        raise PermanentError("fichier du rendu introuvable dans le stockage") from e
    info = probe(out)
    expected = words_between(read_transcript(ctx.video_id)["words"], start, end)
    heard_start, heard_end, words_match = [], [], {}
    first_ok = last_ok = True  # sans mots attendus, les bornes sont sans objet (no_words bloque)
    levels = {}
    if expected:
        source = ws.fetch(source_key(ctx.video_id))
        edge_start, edge_end, speech, noise = cut_levels(source, start, end)
        # Début ou fin de la source : pas une coupe (rien avant, rien après), même si la source y est coupée en plein son.
        first_ok = start < WINDOW_S or cut_ok(edge_start, speech, noise)
        last_ok = end > probe(source).duration - WINDOW_S or cut_ok(edge_end, speech, noise)
        levels = {"edge_db_start": round(edge_start, 1), "edge_db_end": round(edge_end, 1),
                  "speech_db": round(speech, 1), "noise_floor_db": round(noise, 1)}
        # Retranscription de 3 s sans contexte : Whisper se trompe souvent (« monstre » pour « monstrueux ») ;
        # gardée pour information, elle ne décide plus des coupes.
        heard_start = hear(read_audio(out, 0, EDGE_S), inputs["language"])[:3]
        heard_end = hear(read_audio(out, max(0.0, info.duration - EDGE_S), None), inputs["language"])[-3:]
        words_match = {"words_match_start": boundary_ok(expected[0]["w"], heard_start),
                       "words_match_end": boundary_ok(expected[-1]["w"], heard_end)}
    fmt_ok = (info.width, info.height) == (1080, 1920) and info.fps_str == inputs["fps_str"]
    shown = inp.words if montage else expected  # sous-titres affichés (mots corrigés dans l'éditeur)
    score, report = evaluate(first_ok, last_ok, inp.plan.fallback_ratio(),
                             overflowing_groups(shown, inp.tpl, title=inp.title), loudness(out), fmt_ok,
                             has_words=bool(expected))
    report["details"].update(levels, heard_start=heard_start, heard_end=heard_end, **words_match)
    sheet = ws.path("qa.png")
    contact_sheet(out, sheet)
    ws.publish(sheet, qa_key(ctx.video_id, ctx.clip_id), "image/png")
    if montage is not None:  # clip monté : l'utilisateur a choisi ses bornes, on signale sans rejeter
        report["warnings"], report["blocking"] = report["blocking"], []
    if inp.tpl.layout == "camsplit":
        # webcam introuvable : rendu avec la mise en page automatique, signalé sans rejeter le clip
        report["details"]["layout"] = "camsplit" if inp.cam is not None else "auto"
        report["details"]["cam_box"] = ctx.cam_box    # None : pas cherchée, [] : pas de webcam
        if inp.cam is None:
            report.setdefault("warnings", []).append("no_webcam")
    state = ClipState.AUTO_REJECTED if report["blocking"] else ClipState.TO_REVIEW
    return {"qa_score": score, "qa_report": report, "state": state.value}


def apply_result(s: Session, task: Task, result: dict) -> None:
    clip = s.get(Clip, task.clip_id)
    clip.qa_score, clip.qa_report, clip.state = result["qa_score"], result["qa_report"], result["state"]


def qa(s: Session, task: Task, hear: Hear | None = None) -> None:
    run_local(s, task, build_inputs, compute, apply_result, hear=hear)
```

- [ ] **Étape 6 : lancer les tests**

```bash
docker compose run --rm test pytest -q tests/pipeline tests/api/test_editor_api.py tests/montage
docker compose --profile tools run --rm test-gpu pytest -q -m gpu tests/e2e/test_pipeline_gpu.py
```

Attendu : tout passe, `git diff --stat tests/` vide (aucun test modifié). Le bout en bout GPU (worker local, trois
temps à la suite) donne toujours une vidéo `done` avec un clip `to_review`.

- [ ] **Étape 7 : commit**

```bash
git add clipfactory/storage.py clipfactory/pipeline/render/prepare.py clipfactory/pipeline/render/handler.py \
  clipfactory/pipeline/qa.py
git commit -m "refactor(rendu): contexte de rendu sans base, rendu et contrôle qualité en trois temps"
```

---
### Tâche 5 : mode GPU, présence des workers et tâches GPU hors base (`gpu_state`, `gpu_jobs`)

**Fichiers :**
- Créer : `clipfactory/gpu_state.py`, `clipfactory/gpu_jobs.py`, `tests/gpu_fakes.py`, `tests/test_gpu_state.py`,
  `tests/test_gpu_jobs.py`
- Modifier : `clipfactory/workers/run.py`

**Interfaces :**
- Produit (`clipfactory.gpu_state`) : `MODES = ("runpod", "local", "hybride")`, `LOCAL_SEEN_S = 60`,
  `get_mode(s) -> str`, `set_mode(s, mode)`, `touch_worker(s, name, kind, now=None)`, `local_alive(s, now=None) ->
  bool`, `ready_count(s, now=None) -> int` (tâches GPU prêtes, abandonnées comprises), `status(s, now=None) ->
  dict`, `default_worker_name() -> str`. Aucune de ces fonctions ne valide : l'appelant valide.
- Produit (`clipfactory.gpu_jobs`) : `Job` (pydantic : `v, task_id, attempts, kind, inputs, lease_s`),
  `claim_job(sf, kinds, lease_s, *, worker) -> Job | None`, `heartbeat_job(sf, task_id, attempts, lease_s) ->
  bool`, `complete_job(sf, task_id, attempts, result, *, worker, billed_ms=None) -> "done" | "already" | "lost" |
  "rejected"`, `fail_job(sf, task_id, attempts, error, permanent, *, worker, billed_ms=None) -> "failed" | "retry" |
  "lost"`, `release_job(sf, task_id, attempts) -> bool`. `worker` = `local` | `runpod` (colonne
  `usage_cost.worker`).
- Modifie (`workers/run.py`) : `_safe_usage(s, task, duration_ms, *, worker="local", billed_ms=None)`,
  `_record_failure(…, worker="local", billed_ms=None) -> "failed" | "retry" | "lost"` ; comportement du worker local
  inchangé.
- Produit (`tests/gpu_fakes.py`) : `install_fake_steps(monkeypatch, *, inputs_error=None, apply_error=None,
  compute=None) -> list` (journal des applications).

- [ ] **Étape 1 : tests (ils échouent)**

`tests/gpu_fakes.py` :

```python
"""Doublures du calcul distant : fausses étapes GPU (et, tâche 8, faux RunPod). Aucun réseau."""
from clipfactory.pipeline.steps import Step


def install_fake_steps(monkeypatch, *, inputs_error=None, apply_error=None, compute=None):
    """Remplace les cinq étapes GPU par une étape simulée ; renvoie le journal des résultats appliqués."""
    from clipfactory import gpu_jobs
    from clipfactory.pipeline import steps
    applied = []

    def build_inputs(s, task):
        if inputs_error is not None:
            raise inputs_error
        return {"task": task.id, "kind": task.kind}

    def default_compute(inputs, ws):
        return {"seen": inputs["task"]}

    def apply_result(s, task, result):
        if apply_error is not None:
            raise apply_error
        applied.append((task.id, result))

    fake = Step(build_inputs, compute or default_compute, apply_result)
    monkeypatch.setattr(gpu_jobs, "step", lambda kind: fake)
    monkeypatch.setattr(steps, "step", lambda kind: fake)
    return applied
```

`tests/test_gpu_state.py` :

```python
from datetime import timedelta

from clipfactory import gpu_state
from clipfactory.db.models import AppSetting, GpuJob, GpuWorker, TaskKind, TaskState
from clipfactory.queue import MAX_ATTEMPTS, enqueue, utcnow
from clipfactory.settings import get_settings


def test_mode_defaults_to_the_environment_then_to_the_database(session, monkeypatch):
    monkeypatch.setenv("CF_GPU_MODE", "hybride")
    get_settings.cache_clear()
    assert gpu_state.get_mode(session) == "hybride"
    gpu_state.set_mode(session, "runpod")
    gpu_state.set_mode(session, "local")          # deuxième écriture : mise à jour, pas de doublon
    session.commit()
    assert gpu_state.get_mode(session) == "local" and session.query(AppSetting).count() == 1
    session.get(AppSetting, "gpu_mode").value = "nimporte"
    assert gpu_state.get_mode(session) == "hybride"   # valeur illisible : celle de l'environnement
    get_settings.cache_clear()


def test_presence_is_fresh_for_60_seconds(session):
    now = utcnow()
    assert gpu_state.local_alive(session, now) is False
    gpu_state.touch_worker(session, "pc-elies", "local", now - timedelta(seconds=59))
    gpu_state.touch_worker(session, "rp-1", "runpod", now)       # une machine RunPod ne compte pas comme le PC
    session.commit()
    assert gpu_state.local_alive(session, now) is True
    assert gpu_state.local_alive(session, now + timedelta(seconds=2)) is False
    gpu_state.touch_worker(session, "pc-elies", "local", now)
    session.commit()
    assert session.query(GpuWorker).count() == 2 and gpu_state.local_alive(session, now + timedelta(seconds=2))


def test_ready_count_counts_ready_and_abandoned_gpu_tasks(session, video):
    now = utcnow()
    enqueue(session, TaskKind.TRANSCRIBE, video_id=video.id)
    enqueue(session, TaskKind.RENDER, video_id=video.id, not_before=now + timedelta(minutes=5))   # pas encore
    enqueue(session, TaskKind.INGEST, video_id=video.id)                                        # worker io
    dead = enqueue(session, TaskKind.QA, video_id=video.id)
    dead.state, dead.attempts, dead.lease_until = TaskState.RUNNING, 1, now - timedelta(seconds=1)
    spent = enqueue(session, TaskKind.QA, video_id=video.id)
    spent.state, spent.attempts, spent.lease_until = TaskState.RUNNING, MAX_ATTEMPTS, now - timedelta(seconds=1)
    session.commit()
    assert gpu_state.ready_count(session, now) == 2


def test_status_lists_workers_and_runpod_jobs(session, video):
    now = utcnow()
    t = enqueue(session, TaskKind.RENDER, video_id=video.id)
    t.state, t.attempts, t.lease_until = TaskState.RUNNING, 1, now + timedelta(minutes=5)
    pc = enqueue(session, TaskKind.QA, video_id=video.id)
    pc.state, pc.attempts, pc.lease_until = TaskState.RUNNING, 1, now + timedelta(minutes=5)
    session.add(GpuJob(task_id=t.id, attempts=1, kind="render", runpod_id="rp-abc"))
    gpu_state.touch_worker(session, "pc-elies", "local", now - timedelta(seconds=4))
    session.commit()
    st = gpu_state.status(session, now)
    assert st["mode"] == "local" and st["ready"] == 0 and st["running_local"] == 1 and st["local_alive"] is True
    assert st["workers"] == [{"name": "pc-elies", "kind": "local", "seen_s": 4}]
    assert [(j["task_id"], j["kind"], j["runpod_id"]) for j in st["inflight"]] == [(t.id, "render", "rp-abc")]
    assert st["runpod_configured"] is False and st["max_inflight"] == 3
```

`tests/test_gpu_jobs.py` :

```python
from datetime import timedelta

import pytest

from clipfactory import gpu_jobs
from clipfactory.db.models import GPU_KINDS, Task, TaskKind, TaskState, UsageCost, Video, VideoState
from clipfactory.errors import PermanentError
from clipfactory.pipeline.steps import STEPS_VERSION
from clipfactory.queue import enqueue, utcnow
from tests.gpu_fakes import install_fake_steps


def add_task(sf, video, kind=TaskKind.TRANSCRIBE):
    with sf() as s:
        t = enqueue(s, kind, video_id=video.id)
        s.commit()
        return t.id


def get(sf, tid):
    with sf() as s:
        return s.get(Task, tid)


def pending_kinds(sf):
    with sf() as s:
        return [t.kind for t in s.query(Task).filter(Task.state == TaskState.PENDING).order_by(Task.id)]


def test_claim_job_gives_inputs_and_a_lease(sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="local")
    assert (job.task_id, job.attempts, job.kind, job.lease_s, job.v) == (tid, 1, "transcribe", 120, STEPS_VERSION)
    assert job.inputs == {"task": tid, "kind": "transcribe"}
    t = get(sf, tid)
    assert t.state == TaskState.RUNNING and 100 < (t.lease_until - utcnow()).total_seconds() <= 120
    assert gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="local") is None


def test_io_tasks_are_never_handed_to_gpu_workers(sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    add_task(sf, video, TaskKind.INGEST)
    assert gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="local") is None


def test_impossible_inputs_fail_the_task_and_claim_moves_on(sf, video, monkeypatch):
    install_fake_steps(monkeypatch, inputs_error=PermanentError("vidéo source supprimée"))
    tid = add_task(sf, video)
    assert gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="local") is None
    t = get(sf, tid)
    assert t.state == TaskState.FAILED and "vidéo source supprimée" in t.error
    with sf() as s:
        assert s.get(Video, video.id).state == VideoState.FAILED


def test_complete_applies_chains_and_records_the_real_cost(sf, video, monkeypatch):
    applied = install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="runpod")
    assert gpu_jobs.complete_job(sf, tid, job.attempts, {"seen": tid}, worker="runpod", billed_ms=4000) == "done"
    assert applied == [(tid, {"seen": tid})]
    assert get(sf, tid).state == TaskState.DONE and pending_kinds(sf) == ["select"]
    with sf() as s:
        row = s.query(UsageCost).one()
        assert (row.task_id, row.worker, row.billed_ms) == (tid, "runpod", 4000)
        assert row.gpu_eur == pytest.approx(4 * 0.000165) and row.duration_ms >= 0


def test_complete_twice_is_idempotent(sf, video, monkeypatch):
    applied = install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="local")
    assert gpu_jobs.complete_job(sf, tid, job.attempts, {"seen": tid}, worker="local") == "done"
    assert gpu_jobs.complete_job(sf, tid, job.attempts, {"seen": tid}, worker="local") == "already"
    assert len(applied) == 1 and pending_kinds(sf) == ["select"]
    with sf() as s:
        assert s.query(UsageCost).count() == 1


def test_stale_attempt_is_lost_everywhere(sf, video, monkeypatch):
    applied = install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="local")
    with sf() as s:                                  # bail expiré puis tâche reprise par une autre machine
        s.get(Task, tid).attempts += 1
        s.commit()
    assert gpu_jobs.heartbeat_job(sf, tid, job.attempts, 120) is False
    assert gpu_jobs.complete_job(sf, tid, job.attempts, {"seen": tid}, worker="local") == "lost"
    assert gpu_jobs.fail_job(sf, tid, job.attempts, "boum", False, worker="local") == "lost"
    assert gpu_jobs.release_job(sf, tid, job.attempts) is False
    assert applied == [] and get(sf, tid).state == TaskState.RUNNING


def test_heartbeat_extends_the_lease(sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 10, worker="local")
    assert gpu_jobs.heartbeat_job(sf, tid, job.attempts, 120) is True
    assert (get(sf, tid).lease_until - utcnow()).total_seconds() > 100


def test_rejected_result_fails_the_attempt(sf, video, monkeypatch):
    install_fake_steps(monkeypatch, apply_error=RuntimeError("résultat incomplet"))
    tid = add_task(sf, video)
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="local")
    assert gpu_jobs.complete_job(sf, tid, job.attempts, {}, worker="local") == "rejected"
    t = get(sf, tid)
    assert t.state == TaskState.PENDING and "résultat refusé" in t.error and t.not_before > utcnow()
    assert pending_kinds(sf) == ["transcribe"]                      # rien d'enchaîné


def test_fail_retries_then_fails_for_good_with_its_cost(sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="runpod")
    assert gpu_jobs.fail_job(sf, tid, job.attempts, "CUDA out of memory", False, worker="runpod",
                             billed_ms=3000) == "retry"
    t = get(sf, tid)
    assert t.state == TaskState.PENDING and t.not_before > utcnow() + timedelta(seconds=50)
    with sf() as s:
        s.get(Task, tid).not_before = None
        s.commit()
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="runpod")
    assert gpu_jobs.fail_job(sf, tid, job.attempts, "fichier illisible", True, worker="runpod",
                             billed_ms=2000) == "failed"
    with sf() as s:
        assert s.get(Video, video.id).state == VideoState.FAILED
        row = s.query(UsageCost).one()                              # seule la tentative finale est comptée
        assert (row.worker, row.billed_ms) == ("runpod", 2000)


def test_release_does_not_count_an_attempt(sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    job = gpu_jobs.claim_job(sf, GPU_KINDS, 120, worker="runpod")
    assert gpu_jobs.release_job(sf, tid, job.attempts) is True
    t = get(sf, tid)
    assert (t.state, t.attempts, t.lease_until) == (TaskState.PENDING, 0, None)
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_gpu_state.py tests/test_gpu_jobs.py` — attendu :
`ModuleNotFoundError` (`clipfactory.gpu_state`, `clipfactory.gpu_jobs`).

- [ ] **Étape 3 : `clipfactory/gpu_state.py`**

```python
"""Mode GPU (`clip gpu mode`, stocké en base, lu à chaque tour du répartiteur) et présence des workers GPU distants
(dernier signe de vie par l'API des workers). Aucune fonction ne valide : l'appelant valide."""
import socket
from datetime import datetime, timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from clipfactory.db.models import GPU_KINDS, AppSetting, GpuJob, GpuWorker, Task, TaskState
from clipfactory.queue import MAX_ATTEMPTS, utcnow
from clipfactory.settings import get_settings

MODES = ("runpod", "local", "hybride")
MODE_KEY = "gpu_mode"
LOCAL_SEEN_S = 60          # PC « présent » s'il a donné signe de vie depuis moins de 60 s
_GPU = [k.value for k in GPU_KINDS]


def get_mode(s: Session) -> str:
    row = s.get(AppSetting, MODE_KEY)
    return row.value if row is not None and row.value in MODES else get_settings().initial_gpu_mode


def set_mode(s: Session, mode: str) -> None:
    if mode not in MODES:
        raise ValueError(f"mode GPU inconnu : {mode}")
    s.execute(insert(AppSetting).values(key=MODE_KEY, value=mode)
              .on_conflict_do_update(index_elements=["key"], set_={"value": mode, "updated_at": func.now()}))


def touch_worker(s: Session, name: str, kind: str, now: datetime | None = None) -> None:
    now = now or utcnow()
    s.execute(insert(GpuWorker).values(name=name, kind=kind, last_seen_at=now)
              .on_conflict_do_update(index_elements=["name"], set_={"kind": kind, "last_seen_at": now}))


def local_alive(s: Session, now: datetime | None = None) -> bool:
    now = now or utcnow()
    last = s.scalar(select(func.max(GpuWorker.last_seen_at)).where(GpuWorker.kind == "local"))
    return last is not None and last > now - timedelta(seconds=LOCAL_SEEN_S)


def ready_count(s: Session, now: datetime | None = None) -> int:
    """Tâches GPU qu'un worker pourrait réserver maintenant (même règle que queue.claim)."""
    now = now or utcnow()
    ready = and_(Task.state.in_([TaskState.PENDING, TaskState.WAITING_QUOTA]),
                 or_(Task.not_before.is_(None), Task.not_before <= now))
    abandoned = and_(Task.state == TaskState.RUNNING, Task.lease_until < now, Task.attempts < MAX_ATTEMPTS)
    return s.scalar(select(func.count()).select_from(Task).where(Task.kind.in_(_GPU), or_(ready, abandoned)))


def default_worker_name() -> str:
    return (get_settings().worker_name or socket.gethostname())[:40]


def status(s: Session, now: datetime | None = None) -> dict:
    now = now or utcnow()
    settings = get_settings()
    workers = [{"name": w.name, "kind": w.kind, "seen_s": round((now - w.last_seen_at).total_seconds())}
               for w in s.scalars(select(GpuWorker).order_by(GpuWorker.last_seen_at.desc()))]
    inflight = [{"task_id": j.task_id, "kind": j.kind, "runpod_id": j.runpod_id,
                 "since_s": round((now - j.submitted_at).total_seconds())}
                for j in s.scalars(select(GpuJob).order_by(GpuJob.task_id))]
    running_local = s.scalar(select(func.count()).select_from(Task).where(
        Task.state == TaskState.RUNNING, Task.kind.in_(_GPU), Task.lease_until >= now,
        Task.id.not_in(select(GpuJob.task_id))))
    return {"mode": get_mode(s), "initial_mode": settings.initial_gpu_mode, "ready": ready_count(s, now),
            "running_local": running_local, "local_alive": local_alive(s, now),
            "runpod_configured": bool(settings.runpod_api_key and settings.runpod_endpoint_id),
            "max_inflight": settings.runpod_max_inflight, "workers": workers, "inflight": inflight}
```

- [ ] **Étape 4 : `workers/run.py`** — remplacer `_safe_usage` et `_record_failure` par :

```python
def _safe_usage(s: Session, task: Task, duration_ms: int, *, worker: str = "local",
                billed_ms: int | None = None) -> None:
    """Coût de la tâche ; une erreur ici (tarifs illisibles…) est journalisée sans faire échouer la tâche
    (point de sauvegarde : la transaction de la tâche reste valide)."""
    try:
        with s.begin_nested():
            record_usage(s, task, duration_ms, worker=worker, billed_ms=billed_ms)
    except Exception:
        log.exception("tâche %s : coût non enregistré", task.id)
```

```python
def _record_failure(sf: sessionmaker[Session], task_id: int, attempts: int, error: str, *, permanent: bool,
                    duration_ms: int, worker: str = "local", billed_ms: int | None = None) -> str:
    """Échec d'une tentative : "retry" (reprise dans 1, 5 ou 25 min), "failed" (définitif) ou "lost" (bail perdu)."""
    with sf() as s:
        task = lock_if_owned(s, task_id, attempts)
        if task is None:
            s.rollback()
            log.warning("tâche %s : bail perdu, échec ignoré", task_id)
            return "lost"
        final = fail(s, task, error, permanent=permanent)
        if final:
            on_final_failure(s, task)
            _safe_usage(s, task, duration_ms, worker=worker, billed_ms=billed_ms)
        s.commit()
        return "failed" if final else "retry"
```

- [ ] **Étape 5 : `clipfactory/gpu_jobs.py`**

```python
"""Tâches GPU calculées hors de la base (spec D2 §2-3) : réservation avec les entrées de l'étape, bail, application
du résultat côté serveur puis enchaînement (`next_tasks`), dans une transaction.

Servi au PC par l'API des workers (`/workers/*`) et à RunPod par le répartiteur (gpu_dispatch.py). La tentative
(`attempts`) prouve la possession du bail : une machine qui l'a perdu n'écrit plus rien. Les fichiers passent par le
stockage ; ici ne circulent que des JSON."""
import logging
import traceback
from collections.abc import Collection
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker

from clipfactory.blobstore import StorageNotFound
from clipfactory.db.models import Task, TaskKind, TaskState
from clipfactory.errors import PermanentError
from clipfactory.pipeline.graph import next_tasks
from clipfactory.pipeline.steps import STEPS_VERSION, roundtrip, step
from clipfactory.queue import claim, complete, heartbeat, lock_if_owned, release, utcnow
from clipfactory.workers.run import _record_failure, _safe_usage

log = logging.getLogger("clipfactory.gpu_jobs")
Sf = sessionmaker[Session]


class Job(BaseModel):
    """Ce qu'une machine GPU reçoit : la tâche, sa tentative (preuve du bail) et les entrées de l'étape."""
    v: int = STEPS_VERSION
    task_id: int
    attempts: int
    kind: str
    inputs: dict[str, Any]
    lease_s: int


def _error_of(e: Exception) -> tuple[str, bool]:
    """(message, définitif) ; à appeler dans le bloc `except` (trace de la pile en cours)."""
    if isinstance(e, StorageNotFound):
        return f"objet introuvable dans le stockage : {e}", True
    if isinstance(e, PermanentError):
        return str(e), True
    return traceback.format_exc(limit=8), False


def _elapsed_ms(task: Task | None) -> int:
    if task is None or task.started_at is None:
        return 0
    return max(0, int((utcnow() - task.started_at).total_seconds() * 1000))


def claim_job(sf: Sf, kinds: Collection[TaskKind], lease_s: int, *, worker: str) -> Job | None:
    """Réserve la prochaine tâche GPU prête et calcule ses entrées ; une tâche dont les entrées sont impossibles
    (PermanentError, objet absent) échoue tout de suite et la réservation passe à la suivante."""
    while True:
        with sf() as s:
            task = claim(s, kinds, lease_s)
            if task is None:
                return None
            task_id, attempts, kind = task.id, task.attempts, task.kind
            try:
                inputs = roundtrip(step(kind).build_inputs(s, task))
            except Exception as e:
                error, permanent = _error_of(e)
                s.rollback()
            else:
                s.rollback()          # lecture seule : rien à valider
                return Job(task_id=task_id, attempts=attempts, kind=kind, inputs=inputs, lease_s=lease_s)
        log.warning("tâche %s : entrées impossibles : %s", task_id, error.strip().splitlines()[-1])
        _record_failure(sf, task_id, attempts, error, permanent=permanent, duration_ms=0, worker=worker)


def heartbeat_job(sf: Sf, task_id: int, attempts: int, lease_s: int) -> bool:
    with sf() as s:
        return heartbeat(s, task_id, lease_s, attempts)


def complete_job(sf: Sf, task_id: int, attempts: int, result: dict, *, worker: str,
                 billed_ms: int | None = None) -> Literal["done", "already", "lost", "rejected"]:
    """Applique le résultat, termine la tâche, compte son coût et enchaîne, dans une transaction. Rejoué pour une
    tentative déjà terminée : "already", sans effet. Bail perdu : "lost". Résultat inapplicable : "rejected"
    (la tentative échoue et sera réessayée, ou échoue définitivement)."""
    with sf() as s:
        task = lock_if_owned(s, task_id, attempts)
        if task is None:
            current = s.get(Task, task_id)
            done = current is not None and current.state == TaskState.DONE and current.attempts == attempts
            s.rollback()
            return "already" if done else "lost"
        duration_ms = _elapsed_ms(task)
        try:
            step(task.kind).apply_result(s, task, result)
            complete(s, task, duration_ms)
            _safe_usage(s, task, duration_ms, worker=worker, billed_ms=billed_ms)
            next_tasks(s, task)
            s.commit()
            return "done"
        except Exception as e:
            error, permanent = _error_of(e)
            s.rollback()
    log.warning("tâche %s : résultat refusé : %s", task_id, error.strip().splitlines()[-1])
    _record_failure(sf, task_id, attempts, f"résultat refusé : {error}", permanent=permanent,
                    duration_ms=duration_ms, worker=worker, billed_ms=billed_ms)
    return "rejected"


def fail_job(sf: Sf, task_id: int, attempts: int, error: str, permanent: bool, *, worker: str,
             billed_ms: int | None = None) -> Literal["failed", "retry", "lost"]:
    with sf() as s:
        duration_ms = _elapsed_ms(s.get(Task, task_id))
    return _record_failure(sf, task_id, attempts, error[:4000], permanent=permanent, duration_ms=duration_ms,
                           worker=worker, billed_ms=billed_ms)


def release_job(sf: Sf, task_id: int, attempts: int) -> bool:
    """Rend la tâche à la file sans compter de tentative (RunPod injoignable à l'envoi)."""
    with sf() as s:
        task = lock_if_owned(s, task_id, attempts)
        if task is None:
            s.rollback()
            return False
        release(s, task)
        s.commit()
        return True
```

- [ ] **Étape 6 : lancer les tests**

```bash
docker compose run --rm test pytest -q tests/test_gpu_state.py tests/test_gpu_jobs.py tests/test_worker.py \
  tests/test_queue.py
```

Attendu : tout passe (dont `test_cost_error_never_fails_the_task` : la fonction remplacée de `record_usage` lève
toujours, l'erreur reste journalisée).

- [ ] **Étape 7 : commit**

```bash
git add clipfactory/gpu_state.py clipfactory/gpu_jobs.py clipfactory/workers/run.py tests/gpu_fakes.py \
  tests/test_gpu_state.py tests/test_gpu_jobs.py
git commit -m "feat(gpu): mode GPU, présence des workers et tâches GPU hors base"
```

---
### Tâche 6 : API des workers (`/workers/*`) et route Caddy

**Fichiers :**
- Créer : `clipfactory/api/workers.py`, `tests/api/test_workers_api.py`
- Modifier : `clipfactory/api/app.py`, `deploy/Caddyfile`, `tests/test_deploy_files.py`

**Interfaces :**
- Produit : `POST /workers/claim {kinds?}` → 200 `Job` ou 204 ; `POST /workers/heartbeat {task_id, attempts}` →
  200 `{lease_s}` ou 409 ; `POST /workers/complete {task_id, attempts, result}` → 200 `{status: done | already |
  rejected}` ou 409 ; `POST /workers/fail {task_id, attempts, error, permanent}` → 200 `{status: failed | retry}`
  ou 409. En-têtes : `Authorization: Bearer <jeton>` (exigé, comparé en temps constant aux jetons
  `CF_WORKER_TOKEN_LOCAL` → `local` et `CF_WORKER_TOKEN_RUNPOD` → `runpod`), `X-Worker-Name` (facultatif, nom
  affiché, 40 caractères `[A-Za-z0-9_.-]`). Chaque appel authentifié met à jour la présence (`gpu_worker`).
- Produit : dépendance `clipfactory.api.workers.get_sf()` (fabrique de sessions, remplaçable dans les tests).
- Bail des workers distants : `CF_REMOTE_LEASE_S` (120 s).
- Produit (`deploy/Caddyfile`) : `/backend/workers/*` → `api:8000/workers/*` directement (sans le relais de Next).

- [ ] **Étape 1 : tests (ils échouent)** — `tests/api/test_workers_api.py` :

```python
"""API des workers GPU distants : jeton, réservation, bail, résultat idempotent, échec."""
import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app
from clipfactory.api.deps import get_session
from clipfactory.api.workers import get_sf
from clipfactory.db.models import GpuWorker, Task, TaskKind, TaskState, UsageCost
from clipfactory.queue import enqueue
from clipfactory.settings import get_settings
from tests.gpu_fakes import install_fake_steps

LOCAL = "l" * 40
RUNPOD = "r" * 40
ROUTES = ("/workers/claim", "/workers/heartbeat", "/workers/complete", "/workers/fail")


@pytest.fixture
def tokens(monkeypatch):
    monkeypatch.setenv("CF_WORKER_TOKEN_LOCAL", LOCAL)
    monkeypatch.setenv("CF_WORKER_TOKEN_RUNPOD", RUNPOD)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def client(sf, tokens):
    def override():
        with sf() as s:
            yield s

    app.dependency_overrides[get_session] = override
    app.dependency_overrides[get_sf] = lambda: sf
    yield TestClient(app)
    app.dependency_overrides.clear()


def auth(token=LOCAL, name="pc-test"):
    return {"Authorization": f"Bearer {token}", "X-Worker-Name": name}


def add_task(sf, video, kind=TaskKind.TRANSCRIBE):
    with sf() as s:
        t = enqueue(s, kind, video_id=video.id)
        s.commit()
        return t.id


def test_every_route_needs_a_worker_token(client):
    for path in ROUTES:
        for headers in ({}, {"Authorization": "Bearer faux"}, {"X-Admin-Token": "test-admin"}):
            r = client.post(path, json={}, headers=headers)
            assert r.status_code == 401 and r.json()["detail"] == "jeton de worker requis", (path, headers)


def test_routes_are_closed_when_no_token_is_configured(client, monkeypatch):
    monkeypatch.setenv("CF_WORKER_TOKEN_LOCAL", "")
    monkeypatch.setenv("CF_WORKER_TOKEN_RUNPOD", "")
    get_settings.cache_clear()
    assert client.post("/workers/claim", json={}, headers={"Authorization": "Bearer "}).status_code == 401


def test_claim_heartbeat_complete_cycle(client, sf, video, monkeypatch):
    applied = install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    r = client.post("/workers/claim", json={}, headers=auth())
    assert r.status_code == 200, r.text
    job = r.json()
    assert (job["task_id"], job["attempts"], job["kind"], job["lease_s"], job["v"]) == (tid, 1, "transcribe", 120, 1)
    assert job["inputs"] == {"task": tid, "kind": "transcribe"}
    assert client.post("/workers/claim", json={}, headers=auth()).status_code == 204
    beat = client.post("/workers/heartbeat", json={"task_id": tid, "attempts": 1}, headers=auth())
    assert beat.status_code == 200 and beat.json() == {"lease_s": 120}
    body = {"task_id": tid, "attempts": 1, "result": {"seen": tid}}
    assert client.post("/workers/complete", json=body, headers=auth()).json() == {"status": "done"}
    again = client.post("/workers/complete", json=body, headers=auth())
    assert again.status_code == 200 and again.json() == {"status": "already"}
    assert applied == [(tid, {"seen": tid})]
    with sf() as s:
        assert s.get(Task, tid).state == TaskState.DONE
        assert s.query(UsageCost).one().worker == "local"
        w = s.get(GpuWorker, "pc-test")
        assert w.kind == "local" and w.last_seen_at is not None


def test_runpod_token_is_counted_as_runpod(client, sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    client.post("/workers/claim", json={}, headers=auth(RUNPOD, "rp-pod"))
    client.post("/workers/complete", json={"task_id": tid, "attempts": 1, "result": {}}, headers=auth(RUNPOD))
    with sf() as s:
        assert s.query(UsageCost).one().worker == "runpod"
        assert s.get(GpuWorker, "rp-pod").kind == "runpod"


def test_worker_name_is_cleaned(client, sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    client.post("/workers/claim", json={}, headers=auth(name="pc <script>" + "x" * 60))
    with sf() as s:
        (w,) = s.query(GpuWorker).all()
        assert w.name == ("pcscript" + "x" * 60)[:40]
    client.post("/workers/claim", json={}, headers={"Authorization": f"Bearer {LOCAL}"})
    with sf() as s:
        assert s.get(GpuWorker, "local") is not None                 # sans nom : le type de machine


def test_lost_lease_gives_409(client, sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    client.post("/workers/claim", json={}, headers=auth())
    with sf() as s:
        s.get(Task, tid).attempts += 1
        s.commit()
    ref = {"task_id": tid, "attempts": 1}
    r = client.post("/workers/heartbeat", json=ref, headers=auth())
    assert r.status_code == 409 and r.json()["detail"] == "bail perdu : tâche reprise ailleurs"
    r = client.post("/workers/complete", json={**ref, "result": {}}, headers=auth())
    assert r.status_code == 409 and r.json()["detail"] == "bail perdu : résultat ignoré"
    assert client.post("/workers/fail", json={**ref, "error": "x"}, headers=auth()).status_code == 409


def test_fail_route(client, sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    client.post("/workers/claim", json={}, headers=auth())
    r = client.post("/workers/fail", json={"task_id": tid, "attempts": 1, "error": "illisible", "permanent": True},
                    headers=auth())
    assert r.json() == {"status": "failed"}
    with sf() as s:
        t = s.get(Task, tid)
        assert t.state == TaskState.FAILED and t.error == "illisible"


def test_only_gpu_kinds_can_be_claimed(client, sf, video, monkeypatch):
    install_fake_steps(monkeypatch)
    add_task(sf, video, TaskKind.RENDER)
    assert client.post("/workers/claim", json={"kinds": ["ingest"]}, headers=auth()).status_code == 422
    assert client.post("/workers/claim", json={"kinds": []}, headers=auth()).status_code == 422
    assert client.post("/workers/claim", json={"kinds": ["qa"]}, headers=auth()).status_code == 204
    assert client.post("/workers/claim", json={"kinds": ["render"]}, headers=auth()).status_code == 200
```

`tests/test_deploy_files.py`, ajouter :

```python
def test_caddy_sends_the_workers_api_straight_to_the_api():
    text = (ROOT / "deploy" / "Caddyfile").read_text(encoding="utf-8")
    block = text.split("handle /backend/workers/*", 1)[1].split("}", 1)[0]
    assert "uri strip_prefix /backend" in block and "reverse_proxy api:8000" in block
    assert text.index("handle /backend/workers/*") < text.index("reverse_proxy web:3000")
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/api/test_workers_api.py tests/test_deploy_files.py` — attendu :
`ModuleNotFoundError` (`clipfactory.api.workers`) et échec du test Caddy.

- [ ] **Étape 3 : `clipfactory/api/workers.py`**

```python
"""API des workers GPU distants (spec D2 §2) : réserver une tâche avec ses entrées, renouveler le bail, rendre le
résultat ou l'échec. Jeton de worker exigé (Authorization: Bearer …), comparé en temps constant ; un jeton par type
de machine (local : PC, runpod : machine RunPod en mode tirage). Les fichiers ne passent jamais par ici : ils vont
au stockage (clé R2 « workers »). En prod : https://clipy.fr/backend/workers/*, envoyé par Caddy à l'API."""
import hmac
import re
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.orm import Session, sessionmaker

from clipfactory import gpu_jobs
from clipfactory.db.models import GPU_KINDS, TaskKind
from clipfactory.gpu_state import touch_worker
from clipfactory.settings import get_settings

router = APIRouter(prefix="/workers")


def get_sf() -> sessionmaker[Session]:
    from clipfactory.db.session import session_factory
    return session_factory()


def worker_kind(request: Request) -> str:
    """Type de machine du jeton présenté ; 401 sans jeton valable (dépendance : passe avant la lecture du corps)."""
    settings = get_settings()
    given = request.headers.get("authorization", "").removeprefix("Bearer ").strip().encode()
    found = None
    for kind, token in (("local", settings.worker_token_local), ("runpod", settings.worker_token_runpod)):
        if token and hmac.compare_digest(given, token.encode()):
            found = kind
    if found is None:
        raise HTTPException(401, "jeton de worker requis")
    return found


SfDep = Annotated[sessionmaker, Depends(get_sf)]
KindDep = Annotated[str, Depends(worker_kind)]


def _seen(sf: sessionmaker, request: Request, kind: str) -> None:
    name = re.sub(r"[^A-Za-z0-9_.-]", "", request.headers.get("x-worker-name", ""))[:40] or kind
    with sf() as s:
        touch_worker(s, name, kind)
        s.commit()


class ClaimIn(BaseModel):
    kinds: list[TaskKind] = Field(default_factory=lambda: sorted(GPU_KINDS))

    @field_validator("kinds")
    @classmethod
    def _gpu_only(cls, value: list[TaskKind]) -> list[TaskKind]:
        if not value or not set(value) <= GPU_KINDS:
            raise ValueError("types de tâches GPU seulement : " + ", ".join(sorted(GPU_KINDS)))
        return value


class TaskRef(BaseModel):
    task_id: int
    attempts: int = Field(ge=1)


class CompleteIn(TaskRef):
    result: dict[str, Any]


class FailIn(TaskRef):
    error: str = Field(max_length=20000)
    permanent: bool = False


@router.post("/claim")
def claim(body: ClaimIn, kind: KindDep, request: Request, sf: SfDep):
    _seen(sf, request, kind)
    job = gpu_jobs.claim_job(sf, set(body.kinds), get_settings().remote_lease_s, worker=kind)
    if job is None:
        return Response(status_code=204)
    return job.model_dump()


@router.post("/heartbeat")
def heartbeat(body: TaskRef, kind: KindDep, request: Request, sf: SfDep) -> dict:
    _seen(sf, request, kind)
    lease_s = get_settings().remote_lease_s
    if not gpu_jobs.heartbeat_job(sf, body.task_id, body.attempts, lease_s):
        raise HTTPException(409, "bail perdu : tâche reprise ailleurs")
    return {"lease_s": lease_s}


@router.post("/complete")
def complete(body: CompleteIn, kind: KindDep, request: Request, sf: SfDep) -> dict:
    _seen(sf, request, kind)
    outcome = gpu_jobs.complete_job(sf, body.task_id, body.attempts, body.result, worker=kind)
    if outcome == "lost":
        raise HTTPException(409, "bail perdu : résultat ignoré")
    return {"status": outcome}


@router.post("/fail")
def fail(body: FailIn, kind: KindDep, request: Request, sf: SfDep) -> dict:
    _seen(sf, request, kind)
    outcome = gpu_jobs.fail_job(sf, body.task_id, body.attempts, body.error, body.permanent, worker=kind)
    if outcome == "lost":
        raise HTTPException(409, "bail perdu : résultat ignoré")
    return {"status": outcome}
```

- [ ] **Étape 4 : brancher le routeur** — dans `clipfactory/api/app.py`, avec les autres imports de routeurs :
`from clipfactory.api.workers import router as workers_router  # noqa: E402`, puis
`app.include_router(workers_router)` après `app.include_router(health_router)`.

- [ ] **Étape 5 : Caddy** — dans `deploy/Caddyfile`, juste après le bloc `handle /backend/billing/webhook { … }`,
ajouter :

```
	# workers GPU distants (PC) : jeton exigé par l'API ; directement vers l'API, sans le relais de Next
	handle /backend/workers/* {
		uri strip_prefix /backend
		reverse_proxy api:8000
	}
```

- [ ] **Étape 6 : lancer les tests**

```bash
docker compose run --rm test pytest -q tests/api/test_workers_api.py tests/test_deploy_files.py tests/api/test_access.py
./scripts/check-deploy.sh
```

Attendu : tout passe ; `check-deploy.sh` valide le Caddyfile.

- [ ] **Étape 7 : commit**

```bash
git add clipfactory/api/workers.py clipfactory/api/app.py deploy/Caddyfile tests/api/test_workers_api.py \
  tests/test_deploy_files.py
git commit -m "feat(api): API des workers GPU distants avec jeton par machine"
```

---
### Tâche 7 : worker GPU distant (PC) et point d'entrée RunPod

**Fichiers :**
- Créer : `clipfactory/workers/remote.py`, `clipfactory/workers/runpod_handler.py`, `tests/test_remote_worker.py`
- Modifier : `clipfactory/workers/run.py`, `compose.yaml`

**Interfaces :**
- Produit (`clipfactory.workers.remote`) : `BEAT_S = 20.0`, `POLL_S = 5.0`, `execute(job: dict) -> dict` (sortie
  `{"ok": True, "result", "compute_ms"}` ou `{"ok": False, "permanent", "message"}` ; jamais de clé `error`, que le
  SDK RunPod prendrait pour un échec de la machine), `ApiUnavailable`, `ApiRefused`, `ApiClient(http)` avec
  `from_settings()`, `claim(kinds) -> dict | None`, `heartbeat(task_id, attempts) -> bool`, `complete(…) -> str`,
  `fail(…) -> str` ; `process_remote(client, kinds=GPU_KINDS, beat_s=BEAT_S) -> bool` ; `main()`.
- Produit (`clipfactory.workers.runpod_handler`) : `handler(job) -> dict` (`{"input": {"kind": "ping", "warm":
  bool}}` → état de la machine ; sinon `execute`), `ping(warm) -> dict`, `main()` (seul endroit qui importe
  `runpod`).
- Modifie : `python -m clipfactory.workers.run gpu` avec `CF_WORKER_REMOTE=1` lance `remote.main()` (aucune base).
- Produit (`compose.yaml`) : jeton de développement `CF_WORKER_TOKEN_LOCAL` pour `api` et `worker-io`
  (`${CF_WORKER_TOKEN_LOCAL:-dev-worker-token-0123456789abcdef0123}`), service `worker-gpu-distant` (profil
  `distant`, adresse de base invalide).

- [ ] **Étape 1 : tests (ils échouent)** — `tests/test_remote_worker.py` :

```python
"""Worker GPU distant : cycle complet contre l'API de test (en processus, stockage RustFS), sans accès à la base."""
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app
from clipfactory.api.deps import get_session
from clipfactory.api.workers import get_sf
from clipfactory.blobstore import StorageNotFound
from clipfactory.db.models import Clip, GpuWorker, Moment, Task, TaskKind, TaskState, UsageCost
from clipfactory.errors import PermanentError
from clipfactory.pipeline import steps
from clipfactory.queue import enqueue, utcnow
from clipfactory.settings import get_settings
from clipfactory.workers import remote
from clipfactory.workers.remote import ApiClient, ApiUnavailable, execute, process_remote
from tests.gpu_fakes import install_fake_steps

TOKEN = "w" * 40


@pytest.fixture
def api(sf, monkeypatch):
    monkeypatch.setenv("CF_WORKER_TOKEN_LOCAL", TOKEN)
    get_settings.cache_clear()

    def override():
        with sf() as s:
            yield s

    app.dependency_overrides[get_session] = override
    app.dependency_overrides[get_sf] = lambda: sf
    http = TestClient(app, headers={"Authorization": f"Bearer {TOKEN}", "X-Worker-Name": "pc-test"})
    yield ApiClient(http)
    app.dependency_overrides.clear()
    get_settings.cache_clear()


@pytest.fixture
def no_db(monkeypatch):
    """Le worker distant n'a pas de base : toute ouverture de connexion par son code échoue."""
    from clipfactory.db import session as db_session

    def refuse():
        raise AssertionError("le worker distant a voulu ouvrir la base")

    monkeypatch.setattr(db_session, "get_engine", refuse)


def add_task(sf, video, kind=TaskKind.TRANSCRIBE, **kw):
    with sf() as s:
        t = enqueue(s, kind, video_id=video.id, **kw)
        s.commit()
        return t.id


def job(kind="render", **extra):
    return {"v": steps.STEPS_VERSION, "task_id": 5, "attempts": 1, "kind": kind, "inputs": {"x": 1},
            "lease_s": 120, **extra}


@pytest.mark.parametrize("raised, permanent, text", [
    (PermanentError("fichier illisible"), True, "fichier illisible"),
    (StorageNotFound("videos/1/source.mp4"), True, "objet introuvable dans le stockage : videos/1/source.mp4"),
    (RuntimeError("CUDA out of memory"), False, "CUDA out of memory"),
])
def test_execute_classifies_errors(store, monkeypatch, raised, permanent, text):
    def boom(inputs, ws):
        raise raised

    install_fake_steps(monkeypatch, compute=boom)
    out = execute(job())
    assert out["ok"] is False and out["permanent"] is permanent and text in out["message"]
    assert "error" not in out


def test_execute_success_and_version_check(store, monkeypatch):
    install_fake_steps(monkeypatch, compute=lambda inputs, ws: {"x2": inputs["x"] * 2, "t": (1, 2)})
    out = execute(job())
    assert out["ok"] is True and out["result"] == {"x2": 2, "t": [1, 2]} and out["compute_ms"] >= 0
    old = execute(job(v=0))
    assert old["ok"] is False and old["permanent"] is False and "mettre à jour l'image GPU" in old["message"]


def test_full_cycle_against_the_api_without_database(api, sf, video, monkeypatch, store, no_db):
    applied = install_fake_steps(monkeypatch)
    tid = add_task(sf, video)
    assert process_remote(api, beat_s=0.05) is True
    assert process_remote(api) is False                              # plus rien à faire
    assert applied == [(tid, {"seen": tid})]
    with sf() as s:
        assert s.get(Task, tid).state == TaskState.DONE
        assert s.query(UsageCost).one().worker == "local"
        assert s.get(GpuWorker, "pc-test").kind == "local"


def test_heartbeat_keeps_the_lease_and_the_presence_fresh(api, sf, video, monkeypatch, store):
    def slow(inputs, ws):
        time.sleep(0.4)
        return {}

    install_fake_steps(monkeypatch, compute=slow)
    tid = add_task(sf, video)
    beats, real = [], api.heartbeat
    monkeypatch.setattr(api, "heartbeat", lambda task_id, attempts: beats.append(task_id) or real(task_id, attempts))
    start = utcnow()
    process_remote(api, beat_s=0.1)
    assert len(beats) >= 2 and set(beats) == {tid}                      # signes de vie pendant le calcul
    with sf() as s:
        assert s.get(GpuWorker, "pc-test").last_seen_at > start
        assert s.get(Task, tid).state == TaskState.DONE


def test_result_of_a_lost_lease_is_dropped(api, sf, video, monkeypatch, store):
    def reclaimed(inputs, ws):
        with sf() as s:                                            # une autre machine a repris la tâche
            s.get(Task, inputs["task"]).attempts += 1
            s.commit()
        return {"seen": inputs["task"]}

    applied = install_fake_steps(monkeypatch, compute=reclaimed)
    tid = add_task(sf, video)
    assert process_remote(api) is True
    assert applied == []
    with sf() as s:
        t = s.get(Task, tid)
        assert (t.state, t.attempts) == (TaskState.RUNNING, 2)


def test_failure_is_reported(api, sf, video, monkeypatch, store):
    def bad(inputs, ws):
        raise PermanentError("vidéo sans image")

    install_fake_steps(monkeypatch, compute=bad)
    tid = add_task(sf, video)
    process_remote(api)
    with sf() as s:
        t = s.get(Task, tid)
        assert t.state == TaskState.FAILED and t.error == "vidéo sans image"


def test_result_is_resent_when_the_api_blinks(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        if request.url.path == "/workers/complete" and calls.count("/workers/complete") < 3:
            return httpx.Response(502, text="Bad Gateway")
        return httpx.Response(200, json={"status": "done"})

    monkeypatch.setattr(remote.time, "sleep", lambda s: None)
    client = ApiClient(httpx.Client(transport=httpx.MockTransport(handler), base_url="http://api"))
    assert remote._send(lambda: client.complete(5, 1, {})) == "done"
    assert calls.count("/workers/complete") == 3


def test_api_errors_are_typed():
    down = ApiClient(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)), base_url="http://a"))
    with pytest.raises(ApiUnavailable):
        down.claim(["render"])
    refused = ApiClient(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401)),
                                     base_url="http://a"))
    with pytest.raises(remote.ApiRefused):
        refused.claim(["render"])


def test_runpod_handler_ping_and_job(store, monkeypatch):
    from clipfactory.workers.runpod_handler import handler
    pong = handler({"input": {"kind": "ping"}})
    assert pong["ok"] is True
    info = pong["result"]
    assert info["storage"] is True and info["steps_version"] == steps.STEPS_VERSION and "cuda" in info
    install_fake_steps(monkeypatch)
    assert handler({"input": job(inputs={"task": 3, "kind": "render"})}) == \
        {"ok": True, "result": {"seen": 3}, "compute_ms": pytest.approx(0, abs=5000)}


@pytest.mark.video
def test_remote_refine_matches_local_refine(api, sf, video, data_dir, tmp_path, no_db):
    """Même entrée, même résultat : l'ajustement calculé par le worker distant = celui du worker local."""
    from clipfactory.pipeline.refine import refine
    from clipfactory.storage import source_key, transcript_key
    from tests.helpers import put_json, put_test_video
    from tests.pipeline.test_refine import words

    put_test_video(source_key(video.id), tmp_path, seconds=4,
                   audio_filter="volume=enable='between(t,1.0,1.12)':volume=0")
    put_json(transcript_key(video.id), {"words": words()})
    with sf() as s:
        v = s.get(type(video), video.id)
        v.fps, v.duration_s = 25.0, 4.0
        m = Moment(video_id=video.id, start_s=1.14, end_s=2.6, score=8, hook="", reason="", title_idea="",
                   flags=[], selected=True, prompt_version="select/v1")
        clip = Clip(video_id=video.id, moment=m, start_s=1.14, end_s=2.6)
        s.add(clip)
        s.flush()
        refine(s, enqueue(s, TaskKind.REFINE, clip_id=clip.id))           # worker local (trois temps)
        local = (clip.start_s, clip.end_s)
        clip.start_s, clip.end_s = 1.14, 2.6
        s.query(Task).delete()
        enqueue(s, TaskKind.REFINE, clip_id=clip.id)
        s.commit()
        clip_id = clip.id
    assert process_remote(api) is True                                    # worker distant, sans base
    with sf() as s:
        c = s.get(Clip, clip_id)
        assert (c.start_s, c.end_s) == local and local != (1.14, 2.6)
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_remote_worker.py` — attendu : `ModuleNotFoundError`
(`clipfactory.workers.remote`).

- [ ] **Étape 3 : `clipfactory/workers/remote.py`**

```python
"""Worker GPU distant (spec D2) : calcule les étapes GPU sans accès à la base.

Le PC tire ses tâches par l'API des workers (CF_API_URL, jeton CF_WORKER_TOKEN) ; une machine RunPod reçoit les
siennes du répartiteur (gpu_dispatch.py) et passe aussi par `execute`. Les fichiers vont et viennent par le stockage
(clé R2 « workers »). Pendant un calcul, un signe de vie part toutes les BEAT_S secondes : il renouvelle le bail et
dit au mode hybride que le PC est là.
"""
import logging
import threading
import time
import traceback
from collections.abc import Callable, Collection

import httpx

from clipfactory.blobstore import StorageNotFound
from clipfactory.db.models import GPU_KINDS
from clipfactory.errors import PermanentError
from clipfactory.pipeline.steps import STEPS_VERSION, compute_job, roundtrip
from clipfactory.settings import get_settings

log = logging.getLogger("clipfactory.remote")
BEAT_S = 20.0       # < 60 s : le mode hybride voit le PC présent pendant un long calcul
POLL_S = 5.0        # attente quand il n'y a rien à faire
SEND_TRIES = 5      # résultat déjà dans le stockage : on insiste avant d'abandonner


def execute(job: dict) -> dict:
    """Calcule une tâche reçue (`Job` de gpu_jobs) ; ne lève jamais."""
    if job.get("v") != STEPS_VERSION:
        return {"ok": False, "permanent": False,
                "message": f"tâche au format {job.get('v')}, image GPU au format {STEPS_VERSION} : "
                           "mettre à jour l'image GPU (docs/runpod.md)"}
    t0 = time.monotonic()
    try:
        result = roundtrip(compute_job(job["kind"], job["inputs"], job["task_id"]))
        return {"ok": True, "result": result, "compute_ms": int((time.monotonic() - t0) * 1000)}
    except PermanentError as e:
        return {"ok": False, "permanent": True, "message": str(e)}
    except StorageNotFound as e:
        return {"ok": False, "permanent": True, "message": f"objet introuvable dans le stockage : {e}"}
    except Exception:
        log.exception("tâche %s", job.get("task_id"))
        return {"ok": False, "permanent": False, "message": traceback.format_exc(limit=8)}


class ApiUnavailable(Exception):
    """API injoignable ou en erreur passagère (réseau, 5xx, 429)."""


class ApiRefused(Exception):
    """Jeton de worker refusé (401/403)."""


class ApiClient:
    def __init__(self, http: httpx.Client):
        self.http = http

    @classmethod
    def from_settings(cls) -> "ApiClient":
        from clipfactory.gpu_state import default_worker_name
        settings = get_settings()
        if not settings.worker_token:
            raise SystemExit("CF_WORKER_TOKEN manquant (voir .env.gpu.example)")
        return cls(httpx.Client(base_url=settings.api_url, timeout=60, headers={
            "Authorization": f"Bearer {settings.worker_token}", "X-Worker-Name": default_worker_name()}))

    def _post(self, path: str, body: dict) -> httpx.Response:
        try:
            r = self.http.post(path, json=body)
        except httpx.HTTPError as e:
            raise ApiUnavailable(f"{path} : {e}") from e
        if r.status_code in (401, 403):
            raise ApiRefused(f"{path} : {r.status_code}")
        if r.status_code >= 500 or r.status_code == 429:
            raise ApiUnavailable(f"{path} : {r.status_code}")
        return r

    def claim(self, kinds: Collection) -> dict | None:
        r = self._post("/workers/claim", {"kinds": sorted(str(k) for k in kinds)})
        if r.status_code == 204:
            return None
        r.raise_for_status()
        return r.json()

    def heartbeat(self, task_id: int, attempts: int) -> bool:
        r = self._post("/workers/heartbeat", {"task_id": task_id, "attempts": attempts})
        if r.status_code == 409:
            return False
        r.raise_for_status()
        return True

    def complete(self, task_id: int, attempts: int, result: dict) -> str:
        r = self._post("/workers/complete", {"task_id": task_id, "attempts": attempts, "result": result})
        if r.status_code == 409:
            return "lost"
        r.raise_for_status()
        return r.json()["status"]

    def fail(self, task_id: int, attempts: int, error: str, permanent: bool) -> str:
        r = self._post("/workers/fail", {"task_id": task_id, "attempts": attempts, "error": error[:20000],
                                         "permanent": permanent})
        if r.status_code == 409:
            return "lost"
        r.raise_for_status()
        return r.json()["status"]


class RemoteBeat:
    """Signe de vie toutes les `every_s` secondes tant que la tâche tourne ; s'arrête si le bail est perdu."""

    def __init__(self, client: ApiClient, task_id: int, attempts: int, every_s: float):
        self.client, self.task_id, self.attempts, self.every_s = client, task_id, attempts, every_s
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        while not self._stop.wait(self.every_s):
            try:
                if not self.client.heartbeat(self.task_id, self.attempts):
                    log.warning("tâche %s reprise ailleurs : le résultat sera ignoré", self.task_id)
                    return
            except Exception:  # un raté de signe de vie ne doit pas tuer le calcul
                log.exception("signe de vie")

    def __enter__(self) -> "RemoteBeat":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        self._thread.join(timeout=5)


def _send(call: Callable[[], str]) -> str | None:
    for attempt in range(SEND_TRIES):
        try:
            return call()
        except ApiUnavailable as e:
            log.warning("envoi du résultat impossible (%s), nouvel essai", e)
            time.sleep(min(60, 5 * 2 ** attempt))
    log.error("résultat non transmis : la tâche sera reprise à l'expiration de son bail")
    return None


def process_remote(client: ApiClient, kinds: Collection = GPU_KINDS, beat_s: float = BEAT_S) -> bool:
    """Une tâche : réserver, calculer (avec signes de vie), rendre le résultat ou l'échec. False s'il n'y avait rien."""
    job = client.claim(kinds)
    if job is None:
        return False
    with RemoteBeat(client, job["task_id"], job["attempts"], beat_s):
        out = execute(job)
    if out["ok"]:
        outcome = _send(lambda: client.complete(job["task_id"], job["attempts"], out["result"]))
    else:
        outcome = _send(lambda: client.fail(job["task_id"], job["attempts"], out["message"], out["permanent"]))
    log.info("tâche %s (%s) : %s", job["task_id"], job["kind"], outcome)
    return True


def main() -> None:
    settings = get_settings()
    client = ApiClient.from_settings()
    log.info("worker GPU distant prêt (%s), sans accès à la base", settings.api_url)
    while True:
        try:
            worked = process_remote(client)
        except ApiRefused:
            log.error("jeton refusé par l'API (CF_WORKER_TOKEN) : nouvel essai dans 60 s")
            time.sleep(60)
            worked = False
        except ApiUnavailable as e:
            log.warning("API injoignable : %s", e)
            worked = False
        except Exception:
            log.exception("worker distant")
            worked = False
        if not worked:
            time.sleep(POLL_S)
```

- [ ] **Étape 4 : `clipfactory/workers/runpod_handler.py`**

```python
"""Point d'entrée RunPod Serverless de l'image clipy-gpu (`python -m clipfactory.workers.runpod_handler`).

Chaque travail RunPod = une tâche du pipeline poussée par le répartiteur du VPS (gpu_dispatch.py) : le calcul se fait
sans base, les fichiers passent par R2. `{"kind": "ping"}` répond l'état de la machine (`clip runpod check --ping`),
avec `"warm": true` il charge aussi les modèles (premier téléchargement sur le volume réseau)."""
import logging
import os

from clipfactory import blobstore
from clipfactory.pipeline.steps import STEPS_VERSION
from clipfactory.settings import get_settings
from clipfactory.workers.remote import execute


def ping(warm: bool = False) -> dict:
    settings = get_settings()
    info: dict = {"revision": os.environ.get("CLIPY_REVISION", "dev"), "steps_version": STEPS_VERSION}
    try:
        import torch
        info["cuda"] = torch.cuda.is_available()
        info["gpu"] = torch.cuda.get_device_name(0) if info["cuda"] else None
    except Exception as e:  # image sans torch (tests) ou pilote absent
        info["cuda"], info["gpu"] = False, f"torch indisponible : {e}"
    models = settings.models_path
    if warm:
        from clipfactory.pipeline.analyze.handler import _detector
        from clipfactory.pipeline.transcribe import whisper_model
        models.mkdir(parents=True, exist_ok=True)
        whisper_model(settings.whisper_model)
        _detector(models)
        info["warm"] = True
    info["models_dir"] = str(models)
    info["models"] = sorted(p.name for p in models.iterdir()) if models.is_dir() else []
    info["storage"] = blobstore.ping()
    return {"ok": True, "result": info}


def handler(job: dict) -> dict:
    payload = job.get("input") or {}
    if payload.get("kind") == "ping":
        return ping(bool(payload.get("warm")))
    return execute(payload)


def main() -> None:
    import runpod   # SDK présent seulement dans l'image GPU de production (extra « runpod »)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    runpod.serverless.start({"handler": handler})


if __name__ == "__main__":
    main()
```

- [ ] **Étape 5 : `workers/run.py`** — au début de `main(role)`, juste après `settings = get_settings()` (et avant
`sf = session_factory()`), ajouter :

```python
    if role == "gpu" and settings.worker_remote:
        from clipfactory.workers.remote import main as remote_main
        remote_main()          # PC ou RunPod en mode tirage : aucune connexion à la base
        return
```

(`logging.basicConfig` est déjà appelé avant ; vérifier que `session_factory()` n'est pas appelé avant ce test.)

- [ ] **Étape 6 : Compose de développement** — dans `compose.yaml` :

1. Ancre `x-app`, bloc `environment`, ajouter :

```yaml
    # jeton du worker GPU distant en développement (non secret ; en prod : CF_WORKER_TOKEN_LOCAL de .env.prod)
    CF_WORKER_TOKEN_LOCAL: ${CF_WORKER_TOKEN_LOCAL:-dev-worker-token-0123456789abcdef0123}
```

2. Après le service `worker-gpu`, ajouter :

```yaml
  # Worker GPU en mode distant, comme le PC branché sur la prod : aucune base, l'API (jeton) et le stockage.
  #   docker compose stop worker-gpu && docker compose --profile distant up -d worker-gpu-distant
  worker-gpu-distant:
    <<: *gpu
    profiles: ["distant"]
    depends_on: [api]
    environment:
      CF_WORKER_REMOTE: "1"
      CF_API_URL: http://api:8000
      CF_WORKER_TOKEN: ${CF_WORKER_TOKEN_LOCAL:-dev-worker-token-0123456789abcdef0123}
      CF_WORKER_NAME: pc-dev
      CF_ENV_FILE: ""                 # ni .env ni base : stockage RustFS de développement (valeurs par défaut)
      CF_DATABASE_URL: postgresql+psycopg://aucune:base@base-interdite.invalid:5432/aucune
      NVIDIA_DRIVER_CAPABILITIES: compute,video,utility
    command: python -m clipfactory.workers.run gpu
    restart: unless-stopped
```

- [ ] **Étape 7 : lancer les tests**

```bash
docker compose run --rm test pytest -q tests/test_remote_worker.py tests/test_worker.py
docker compose config --quiet && docker compose --profile distant config --services | grep worker-gpu-distant
```

Attendu : tout passe (dont `test_remote_refine_matches_local_refine` : bornes identiques au flottant près).

- [ ] **Étape 8 : commit**

```bash
git add clipfactory/workers/remote.py clipfactory/workers/runpod_handler.py clipfactory/workers/run.py \
  compose.yaml tests/test_remote_worker.py
git commit -m "feat(gpu): worker GPU distant sans base et point d'entrée RunPod"
```

---
### Tâche 8 : client RunPod et répartiteur (`runpod_api`, `gpu_dispatch`)

**Fichiers :**
- Créer : `clipfactory/runpod_api.py`, `clipfactory/gpu_dispatch.py`, `tests/test_runpod_api.py`,
  `tests/test_gpu_dispatch.py`
- Modifier : `tests/gpu_fakes.py`, `clipfactory/workers/run.py`

**Interfaces :**
- Produit (`clipfactory.runpod_api`) : `RunPodUnavailable`, `RunPodNotFound`, `RunPodClient(api_key, endpoint_id,
  api_url=…, rest_url=…, transport=None)` avec `run(payload, execution_timeout_s) -> str` (identifiant RunPod),
  `runsync(payload, wait_s=120) -> dict`, `status(job_id) -> dict`, `cancel(job_id)`, `health() -> dict`,
  `billing(start, end) -> list[dict]` ; `from_settings() -> RunPodClient | None`.
- Produit (`clipfactory.gpu_dispatch`) : `HYBRID_BACKLOG = 3`, `DOWN_RETRY` (60 s), `DOWN_ALERT` (5 min),
  `should_send(mode, local_alive, backlog) -> bool`, `Dispatcher(sf, client)` avec `tick(now=None) -> int` (tâches
  envoyées), `poll(mode, now)`, `send(inflight, mode, now) -> int` ; `loop(sf, interval_s=None)` (fil du
  worker-io). Le rapprochement de facture s'y branche à la tâche 9 (`sync_billing`).
- Produit (`tests/gpu_fakes.py`) : `FakeRunPod(execute=False)` — mêmes méthodes que `RunPodClient`, sans réseau ;
  `finish(job_id, output, execution_ms=1000, status="COMPLETED")`, attributs `endpoint_id`, `jobs`, `cancelled`, `down`,
  `billing_records`, `ping_result`.
- Charge utile RunPod : `{"input": Job, "policy": {"executionTimeout": délai × 1000, "ttl": (délai + 3600) × 1000}}`.

- [ ] **Étape 1 : tests (ils échouent)**

À la fin de `tests/gpu_fakes.py` :

```python
class FakeRunPod:
    """Point d'accès RunPod simulé. `execute=True` : le travail est calculé par le vrai handler de l'image GPU au
    premier `status` (comme une machine RunPod) ; sinon le test le termine avec `finish`."""

    def __init__(self, execute: bool = False):
        self.execute = execute
        self.endpoint_id = "ep-test"
        self.jobs: dict[str, dict] = {}
        self.cancelled: list[str] = []
        self.down = False
        self.billing_records: list[dict] = []
        self.ping_result: dict = {"cuda": True, "gpu": "NVIDIA L4", "storage": True, "models": ["yolo11n.pt"],
                                  "models_dir": "/runpod-volume/models", "revision": "abc", "steps_version": 1}

    def _check(self):
        from clipfactory.runpod_api import RunPodUnavailable
        if self.down:
            raise RunPodUnavailable("RunPod injoignable (simulé)")

    def run(self, payload: dict, execution_timeout_s: int) -> str:
        self._check()
        job_id = f"rp-{len(self.jobs) + 1}"
        self.jobs[job_id] = {"payload": payload, "status": "IN_QUEUE", "timeout_s": execution_timeout_s}
        return job_id

    def finish(self, job_id: str, output: dict | None, execution_ms: int = 1000, status: str = "COMPLETED"):
        self.jobs[job_id].update(status=status, output=output, executionTime=execution_ms)

    def status(self, job_id: str) -> dict:
        from clipfactory.runpod_api import RunPodNotFound
        self._check()
        job = self.jobs.get(job_id)
        if job is None:
            raise RunPodNotFound(job_id)
        if self.execute and job["status"] == "IN_QUEUE":
            from clipfactory.workers.runpod_handler import handler
            self.finish(job_id, handler({"input": job["payload"]}), execution_ms=1500)
        return {"id": job_id, **{k: job[k] for k in ("status", "output", "executionTime", "error") if k in job}}

    def cancel(self, job_id: str) -> None:
        self.cancelled.append(job_id)

    def health(self) -> dict:
        self._check()
        return {"jobs": {"inQueue": 0, "inProgress": 0, "completed": 3, "failed": 0},
                "workers": {"idle": 1, "running": 0}}

    def runsync(self, payload: dict, wait_s: int = 120) -> dict:
        self._check()
        return {"status": "COMPLETED", "output": {"ok": True, "result": self.ping_result}}

    def billing(self, start, end) -> list[dict]:
        self._check()
        return list(self.billing_records)
```

`tests/test_runpod_api.py` :

```python
"""Client RunPod : requêtes envoyées et erreurs typées, avec un transport simulé (aucun réseau)."""
import json
from datetime import datetime, timezone

import httpx
import pytest

from clipfactory.runpod_api import RunPodClient, RunPodNotFound, RunPodUnavailable, from_settings
from clipfactory.settings import get_settings


def client_with(handler):
    return RunPodClient("rpa_KEY", "ep123", transport=httpx.MockTransport(handler))


def test_run_sends_the_job_with_its_policy():
    seen = {}

    def handler(request):
        seen.update(url=str(request.url), auth=request.headers["authorization"], body=json.loads(request.content))
        return httpx.Response(200, json={"id": "job-1", "status": "IN_QUEUE"})

    assert client_with(handler).run({"task_id": 4}, 1800) == "job-1"
    assert seen["url"] == "https://api.runpod.ai/v2/ep123/run" and seen["auth"] == "Bearer rpa_KEY"
    assert seen["body"] == {"input": {"task_id": 4}, "policy": {"executionTimeout": 1_800_000, "ttl": 5_400_000}}


def test_status_cancel_health_and_runsync_paths():
    paths = []

    def handler(request):
        paths.append((request.method, request.url.path, request.url.query.decode()))
        return httpx.Response(200, json={"status": "COMPLETED", "executionTime": 12})

    c = client_with(handler)
    assert c.status("job-1")["executionTime"] == 12
    c.cancel("job-1")
    c.health()
    c.runsync({"kind": "ping"}, wait_s=90)
    assert paths == [("GET", "/v2/ep123/status/job-1", ""), ("POST", "/v2/ep123/cancel/job-1", ""),
                     ("GET", "/v2/ep123/health", ""), ("POST", "/v2/ep123/runsync", "wait=90000")]


@pytest.mark.parametrize("response, error", [
    (httpx.Response(404, json={"error": "not found"}), RunPodNotFound),
    (httpx.Response(500, text="boom"), RunPodUnavailable),
    (httpx.Response(429, text="slow down"), RunPodUnavailable),
    (httpx.Response(401, text="bad key"), RunPodUnavailable),
])
def test_errors_are_typed(response, error):
    with pytest.raises(error):
        client_with(lambda request: response).status("job-1")


def test_network_error_is_unavailable():
    def handler(request):
        raise httpx.ConnectError("pas de réseau")

    with pytest.raises(RunPodUnavailable, match="injoignable"):
        client_with(handler).run({}, 60)


def test_billing_asks_for_daily_buckets_of_the_endpoint():
    seen = {}

    def handler(request):
        seen["url"] = request.url
        return httpx.Response(200, json=[{"amount": 1.5, "time": "2026-10-03T00:00:00Z", "timeBilledMs": 9000}])

    start = datetime(2026, 10, 1, tzinfo=timezone.utc)
    end = datetime(2026, 10, 3, 12, tzinfo=timezone.utc)
    assert client_with(handler).billing(start, end)[0]["amount"] == 1.5
    url = seen["url"]
    assert url.host == "rest.runpod.io" and url.path == "/v1/billing/endpoints"
    assert dict(url.params) == {"bucketSize": "day", "endpointId": "ep123", "grouping": "endpointId",
                                "startTime": "2026-10-01T00:00:00Z", "endTime": "2026-10-03T12:00:00Z"}


def test_from_settings_needs_key_and_endpoint(monkeypatch):
    monkeypatch.delenv("CF_RUNPOD_API_KEY", raising=False)
    get_settings.cache_clear()
    assert from_settings() is None
    monkeypatch.setenv("CF_RUNPOD_API_KEY", "rpa_x")
    monkeypatch.setenv("CF_RUNPOD_ENDPOINT_ID", "ep9")
    get_settings.cache_clear()
    c = from_settings()
    assert c is not None and c.endpoint_id == "ep9"
    get_settings.cache_clear()
```

`tests/test_gpu_dispatch.py` :

```python
"""Répartiteur RunPod avec un faux RunPod (aucun réseau) : modes, plafond, reprises, bascule, pannes, redémarrage."""
from datetime import timedelta

import pytest

from clipfactory import gpu_state
from clipfactory.db.models import EmailOutbox, GpuJob, Task, TaskKind, TaskState, UsageCost
from clipfactory.gpu_dispatch import Dispatcher, should_send
from clipfactory.queue import enqueue, utcnow
from clipfactory.settings import get_settings
from tests.gpu_fakes import FakeRunPod, install_fake_steps


@pytest.fixture
def mode(sf):
    def set_(value):
        with sf() as s:
            gpu_state.set_mode(s, value)
            s.commit()
    return set_


def add_tasks(sf, video, n, kind=TaskKind.RENDER):
    with sf() as s:
        ids = [enqueue(s, kind, video_id=video.id).id for _ in range(n)]
        s.commit()
        return ids


def task(sf, tid):
    with sf() as s:
        return s.get(Task, tid)


def jobs(sf):
    with sf() as s:
        return {j.task_id: j.runpod_id for j in s.query(GpuJob)}


def pc_seen(sf, seconds_ago):
    with sf() as s:
        gpu_state.touch_worker(s, "pc-elies", "local", utcnow() - timedelta(seconds=seconds_ago))
        s.commit()


@pytest.mark.parametrize("mode_, alive, backlog, expected", [
    ("runpod", True, 0, True), ("local", False, 9, False), ("hybride", True, 3, False),
    ("hybride", True, 4, True), ("hybride", False, 1, True),
])
def test_should_send(mode_, alive, backlog, expected):
    assert should_send(mode_, alive, backlog) is expected


def test_runpod_mode_sends_up_to_the_cap(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("runpod")
    ids = add_tasks(sf, video, 4)
    rp = FakeRunPod()
    assert Dispatcher(sf, rp).tick() == 3                      # CF_RUNPOD_MAX_INFLIGHT = 3
    assert set(jobs(sf)) == set(ids[:3]) and task(sf, ids[3]).state == TaskState.PENDING
    payload = rp.jobs["rp-1"]["payload"]
    assert payload["task_id"] == ids[0] and payload["v"] == 1 and payload["inputs"]["task"] == ids[0]
    assert rp.jobs["rp-1"]["timeout_s"] == 1800 and payload["lease_s"] == get_settings().lease_seconds


def test_completed_job_is_applied_with_its_billed_time(sf, video, monkeypatch, mode):
    applied = install_fake_steps(monkeypatch)
    mode("runpod")
    ids = add_tasks(sf, video, 4)
    rp = FakeRunPod()
    d = Dispatcher(sf, rp)
    d.tick()
    rp.finish("rp-1", {"ok": True, "result": {"seen": ids[0]}}, execution_ms=2000)
    assert d.tick() == 1                                       # la place libérée part aussitôt
    assert task(sf, ids[0]).state == TaskState.DONE and applied == [(ids[0], {"seen": ids[0]})]
    assert ids[0] not in jobs(sf) and ids[3] in jobs(sf)
    with sf() as s:
        row = s.query(UsageCost).one()
        assert (row.worker, row.billed_ms) == ("runpod", 2000) and row.gpu_eur == pytest.approx(2 * 0.000165)
        assert s.query(Task).filter(Task.kind == "qa").count() == 1          # rendu → contrôle qualité


def test_running_jobs_keep_their_lease(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("runpod")
    (tid,) = add_tasks(sf, video, 1)
    rp = FakeRunPod()
    d = Dispatcher(sf, rp)
    d.tick()
    with sf() as s:
        s.get(Task, tid).lease_until = utcnow() + timedelta(seconds=5)
        s.commit()
    rp.jobs["rp-1"]["status"] = "IN_PROGRESS"
    d.tick()
    assert (task(sf, tid).lease_until - utcnow()).total_seconds() > 500


def test_local_mode_sends_nothing_but_finishes_jobs_in_flight(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("runpod")
    a, b = add_tasks(sf, video, 2)
    rp = FakeRunPod()
    d = Dispatcher(sf, rp)
    d.tick()
    mode("local")
    rp.finish("rp-1", {"ok": True, "result": {}})
    add_tasks(sf, video, 1)
    assert d.tick() == 0
    assert task(sf, a).state == TaskState.DONE and len(rp.jobs) == 2


def test_hybrid_waits_for_a_present_pc(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("hybride")
    add_tasks(sf, video, 2)
    pc_seen(sf, 10)
    rp = FakeRunPod()
    assert Dispatcher(sf, rp).tick() == 0 and rp.jobs == {}


def test_hybrid_sends_reinforcement_beyond_three_ready_tasks(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("hybride")
    add_tasks(sf, video, 5)
    pc_seen(sf, 10)
    assert Dispatcher(sf, FakeRunPod()).tick() == 3


def test_hybrid_takes_over_when_the_pc_disappears(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("hybride")
    (tid,) = add_tasks(sf, video, 1)
    with sf() as s:                                          # tâche commencée par le PC, puis plus rien
        t = s.get(Task, tid)
        t.state, t.attempts, t.lease_until = TaskState.RUNNING, 1, utcnow() - timedelta(seconds=1)
        s.commit()
    pc_seen(sf, 180)
    rp = FakeRunPod()
    assert Dispatcher(sf, rp).tick() == 1
    assert task(sf, tid).attempts == 2 and jobs(sf) == {tid: "rp-1"}


def test_runpod_failure_is_retried_then_permanent_output_fails(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("runpod")
    a, b = add_tasks(sf, video, 2)
    rp = FakeRunPod()
    d = Dispatcher(sf, rp)
    d.tick()
    rp.finish("rp-1", None, execution_ms=500, status="FAILED")
    rp.jobs["rp-1"]["error"] = "worker exited"
    rp.finish("rp-2", {"ok": False, "permanent": True, "message": "fichier illisible"})
    mode("local")                                            # pas de nouvel envoi pendant la vérification
    d.tick()
    ta, tb = task(sf, a), task(sf, b)
    assert ta.state == TaskState.PENDING and "RunPod FAILED : worker exited" in ta.error
    assert ta.not_before > utcnow() + timedelta(seconds=50)
    assert tb.state == TaskState.FAILED and tb.error == "fichier illisible" and jobs(sf) == {}


def test_unknown_job_is_retried(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("runpod")
    (tid,) = add_tasks(sf, video, 1)
    rp = FakeRunPod()
    d = Dispatcher(sf, rp)
    d.tick()
    del rp.jobs["rp-1"]                                      # résultat expiré chez RunPod
    mode("local")
    d.tick()
    assert task(sf, tid).state == TaskState.PENDING and "introuvable" in task(sf, tid).error


def test_lost_lease_cancels_the_runpod_job(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("runpod")
    (tid,) = add_tasks(sf, video, 1)
    rp = FakeRunPod()
    d = Dispatcher(sf, rp)
    d.tick()
    with sf() as s:                                          # tâche reprise par une autre machine
        s.get(Task, tid).attempts += 1
        s.commit()
    mode("local")
    d.tick()
    assert rp.cancelled == ["rp-1"] and jobs(sf) == {}


def test_runpod_down_releases_the_task_and_alerts_after_five_minutes(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    monkeypatch.setenv("CF_ADMIN_EMAIL", "admin@clipy.fr")
    get_settings.cache_clear()
    mode("runpod")
    (tid,) = add_tasks(sf, video, 1)
    rp = FakeRunPod()
    rp.down = True
    d = Dispatcher(sf, rp)
    t0 = utcnow()
    assert d.tick(t0) == 0
    t = task(sf, tid)
    assert (t.state, t.attempts) == (TaskState.PENDING, 0) and jobs(sf) == {}
    d.tick(t0 + timedelta(seconds=30))                       # moins de 60 s : pas de nouvel essai
    d.tick(t0 + timedelta(minutes=6))
    with sf() as s:
        alerts = s.query(EmailOutbox).filter(EmailOutbox.template == "admin_alert").all()
        assert [a.context["kind"] for a in alerts] == ["runpod_down"]
    rp.down = False
    assert d.tick(t0 + timedelta(minutes=8)) == 1 and d.down_since is None
    get_settings.cache_clear()


def test_hybrid_does_not_alert_when_runpod_is_down(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    monkeypatch.setenv("CF_ADMIN_EMAIL", "admin@clipy.fr")
    get_settings.cache_clear()
    mode("hybride")
    add_tasks(sf, video, 1)
    rp = FakeRunPod()
    rp.down = True
    d = Dispatcher(sf, rp)
    t0 = utcnow()
    d.tick(t0)
    d.tick(t0 + timedelta(minutes=10))
    with sf() as s:
        assert s.query(EmailOutbox).count() == 0              # en hybride, on attend le PC
    get_settings.cache_clear()


def test_a_restarted_dispatcher_picks_up_jobs_in_flight(sf, video, monkeypatch, mode):
    install_fake_steps(monkeypatch)
    mode("runpod")
    (tid,) = add_tasks(sf, video, 1)
    rp = FakeRunPod()
    Dispatcher(sf, rp).tick()
    rp.finish("rp-1", {"ok": True, "result": {}})
    Dispatcher(sf, rp).tick()                                 # worker-io redémarré
    assert task(sf, tid).state == TaskState.DONE


def test_end_to_end_with_the_real_handler(sf, video, monkeypatch, mode, store):
    applied = install_fake_steps(monkeypatch)
    mode("runpod")
    (tid,) = add_tasks(sf, video, 1)
    d = Dispatcher(sf, FakeRunPod(execute=True))
    d.tick()
    d.tick()
    assert applied == [(tid, {"seen": tid})] and task(sf, tid).state == TaskState.DONE
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_runpod_api.py tests/test_gpu_dispatch.py` — attendu :
`ModuleNotFoundError` (`clipfactory.runpod_api`).

- [ ] **Étape 3 : `clipfactory/runpod_api.py`**

```python
"""Client HTTP de RunPod Serverless (point d'accès de l'image clipy-gpu) et de sa facturation. Seul module qui parle
à RunPod ; les tests lui donnent un transport simulé (aucun réseau)."""
from datetime import datetime, timezone
from typing import Any

import httpx

from clipfactory.settings import get_settings


class RunPodUnavailable(Exception):
    """RunPod injoignable, en erreur, ou clé refusée : réessayer plus tard."""


class RunPodNotFound(Exception):
    """Travail inconnu de RunPod (résultat expiré après 30 min, ou jamais reçu)."""


def _iso(when: datetime) -> str:
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class RunPodClient:
    def __init__(self, api_key: str, endpoint_id: str, api_url: str = "https://api.runpod.ai/v2",
                 rest_url: str = "https://rest.runpod.io/v1", transport: httpx.BaseTransport | None = None):
        self.endpoint_id = endpoint_id
        headers = {"Authorization": f"Bearer {api_key}"}
        self.http = httpx.Client(base_url=f"{api_url.rstrip('/')}/{endpoint_id}", headers=headers, timeout=30,
                                 transport=transport)
        self.rest = httpx.Client(base_url=rest_url, headers=headers, timeout=30, transport=transport)

    def _req(self, client: httpx.Client, method: str, path: str, **kwargs) -> Any:
        try:
            r = client.request(method, path, **kwargs)
        except httpx.HTTPError as e:
            raise RunPodUnavailable(f"RunPod injoignable : {e}") from e
        if r.status_code == 404:
            raise RunPodNotFound(path)
        if r.status_code in (401, 403):
            raise RunPodUnavailable(f"clé RunPod refusée ({r.status_code})")
        if r.status_code >= 400:
            raise RunPodUnavailable(f"RunPod {r.status_code} : {r.text[:300]}")
        return r.json()

    def run(self, payload: dict, execution_timeout_s: int) -> str:
        body = {"input": payload, "policy": {"executionTimeout": execution_timeout_s * 1000,
                                             "ttl": (execution_timeout_s + 3600) * 1000}}
        return self._req(self.http, "POST", "/run", json=body)["id"]

    def runsync(self, payload: dict, wait_s: int = 120) -> dict:
        return self._req(self.http, "POST", "/runsync", params={"wait": wait_s * 1000}, json={"input": payload},
                         timeout=wait_s + 30)

    def status(self, job_id: str) -> dict:
        return self._req(self.http, "GET", f"/status/{job_id}")

    def cancel(self, job_id: str) -> None:
        self._req(self.http, "POST", f"/cancel/{job_id}")

    def health(self) -> dict:
        return self._req(self.http, "GET", "/health")

    def billing(self, start: datetime, end: datetime) -> list[dict]:
        """Facture du point d'accès par jour (montants en dollars, temps facturé en ms)."""
        params = {"bucketSize": "day", "endpointId": self.endpoint_id, "grouping": "endpointId",
                  "startTime": _iso(start), "endTime": _iso(end)}
        return self._req(self.rest, "GET", "/billing/endpoints", params=params)


def from_settings() -> RunPodClient | None:
    s = get_settings()
    if not (s.runpod_api_key and s.runpod_endpoint_id):
        return None
    return RunPodClient(s.runpod_api_key, s.runpod_endpoint_id, s.runpod_api_url, s.runpod_rest_url)
```

- [ ] **Étape 4 : `clipfactory/gpu_dispatch.py`**

```python
"""Répartiteur RunPod (spec D2 §3), fil du worker-io : selon le mode GPU, réserve les tâches GPU prêtes et les envoie
au point d'accès RunPod Serverless (au plus CF_RUNPOD_MAX_INFLIGHT en vol), suit leur statut, renouvelle leur bail,
puis applique le résultat (même logique que POST /workers/complete) ou l'échec (reprises 1, 5, 25 min).

Modes : runpod = tout part sur RunPod ; local = rien (le PC tire ses tâches) ; hybride = RunPod seulement si le PC
n'a pas donné signe de vie depuis 60 s, ou en renfort au-delà de 3 tâches GPU prêtes. Les tâches en vol sont dans
la table gpu_job : un worker-io redémarré reprend leur suivi.
"""
import logging
import time
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from clipfactory import gpu_jobs, gpu_state
from clipfactory.alerts import admin_alert
from clipfactory.db.models import GPU_KINDS, GpuJob
from clipfactory.queue import utcnow
from clipfactory.runpod_api import RunPodClient, RunPodNotFound, RunPodUnavailable, from_settings
from clipfactory.settings import get_settings

log = logging.getLogger("clipfactory.gpu_dispatch")
HYBRID_BACKLOG = 3                       # hybride : au-delà, RunPod vient en renfort du PC
DOWN_RETRY = timedelta(seconds=60)       # RunPod injoignable : nouvel envoi au plus tôt 60 s après
DOWN_ALERT = timedelta(minutes=5)        # mode runpod : alerte si RunPod reste injoignable 5 min
RUNNING = ("IN_QUEUE", "IN_PROGRESS")
ENDED_BADLY = ("FAILED", "CANCELLED", "TIMED_OUT")


def should_send(mode: str, local_alive: bool, backlog: int) -> bool:
    return mode == "runpod" or (mode == "hybride" and (not local_alive or backlog > HYBRID_BACKLOG))


class Dispatcher:
    def __init__(self, sf: sessionmaker[Session], client: RunPodClient):
        self.sf, self.client = sf, client
        self.down_since: datetime | None = None
        self.retry_at: datetime | None = None
        self.last_billing: datetime | None = None

    def tick(self, now: datetime | None = None) -> int:
        """Un tour : suivi des tâches en vol, puis envois selon le mode. Renvoie le nombre de tâches envoyées."""
        now = now or utcnow()
        with self.sf() as s:
            mode = gpu_state.get_mode(s)
        self.poll(mode, now)
        with self.sf() as s:
            alive = gpu_state.local_alive(s, now)
            backlog = gpu_state.ready_count(s, now)
            inflight = s.scalar(select(func.count()).select_from(GpuJob))
        sent = 0
        if should_send(mode, alive, backlog) and (self.retry_at is None or now >= self.retry_at):
            sent = self.send(inflight, mode, now)
        self.sync_billing(now)
        return sent

    def send(self, inflight: int, mode: str, now: datetime) -> int:
        settings = get_settings()
        sent = 0
        while inflight + sent < settings.runpod_max_inflight:
            job = gpu_jobs.claim_job(self.sf, GPU_KINDS, settings.lease_seconds, worker="runpod")
            if job is None:
                break
            try:
                runpod_id = self.client.run(job.model_dump(), settings.runpod_execution_timeout_s)
            except RunPodUnavailable as e:
                gpu_jobs.release_job(self.sf, job.task_id, job.attempts)   # sans compter de tentative
                self._down(mode, str(e), now)
                break
            with self.sf() as s:
                s.add(GpuJob(task_id=job.task_id, attempts=job.attempts, kind=job.kind, runpod_id=runpod_id))
                s.commit()
            log.info("tâche %s (%s) envoyée à RunPod : %s", job.task_id, job.kind, runpod_id)
            self._up()
            sent += 1
        return sent

    def poll(self, mode: str, now: datetime) -> None:
        lease_s = get_settings().lease_seconds
        with self.sf() as s:
            rows = [(j.task_id, j.attempts, j.runpod_id) for j in s.scalars(select(GpuJob).order_by(GpuJob.task_id))]
        for task_id, attempts, runpod_id in rows:
            try:
                st = self.client.status(runpod_id)
            except RunPodNotFound:
                gpu_jobs.fail_job(self.sf, task_id, attempts, "RunPod : travail introuvable (résultat expiré ?)",
                                  False, worker="runpod")
                self._forget(task_id)
                continue
            except RunPodUnavailable as e:
                gpu_jobs.heartbeat_job(self.sf, task_id, attempts, lease_s)    # la machine travaille peut-être
                self._down(mode, str(e), now)
                continue
            self._up()
            status, billed = st.get("status"), st.get("executionTime")
            if status in RUNNING:
                if not gpu_jobs.heartbeat_job(self.sf, task_id, attempts, lease_s):
                    log.warning("tâche %s reprise ailleurs : travail RunPod %s annulé", task_id, runpod_id)
                    self._cancel(runpod_id)
                    self._forget(task_id)
            elif status == "COMPLETED":
                out = st.get("output") or {}
                if out.get("ok"):
                    gpu_jobs.complete_job(self.sf, task_id, attempts, out.get("result") or {}, worker="runpod",
                                          billed_ms=billed)
                else:
                    gpu_jobs.fail_job(self.sf, task_id, attempts, out.get("message") or "RunPod : réponse sans "
                                      "résultat", bool(out.get("permanent")), worker="runpod", billed_ms=billed)
                self._forget(task_id)
            elif status in ENDED_BADLY:
                gpu_jobs.fail_job(self.sf, task_id, attempts, f"RunPod {status} : {st.get('error') or 'sans détail'}",
                                  False, worker="runpod", billed_ms=billed)
                self._forget(task_id)

    def sync_billing(self, now: datetime) -> None:
        """Rapprochement de la facture RunPod (tâche 9)."""

    def _forget(self, task_id: int) -> None:
        with self.sf() as s:
            s.execute(delete(GpuJob).where(GpuJob.task_id == task_id))
            s.commit()

    def _cancel(self, runpod_id: str) -> None:
        try:
            self.client.cancel(runpod_id)
        except (RunPodUnavailable, RunPodNotFound):
            pass

    def _up(self) -> None:
        if self.down_since is not None:
            log.info("RunPod de nouveau joignable")
        self.down_since = self.retry_at = None

    def _down(self, mode: str, error: str, now: datetime) -> None:
        if self.down_since is None:
            self.down_since = now
            log.warning("RunPod injoignable : %s", error)
        self.retry_at = now + DOWN_RETRY
        if mode == "runpod" and now - self.down_since >= DOWN_ALERT:
            minutes = int((now - self.down_since).total_seconds() // 60)
            with self.sf() as s:
                admin_alert(s, "runpod_down", f"RunPod injoignable depuis {minutes} min ({error[:500]}). Les tâches "
                                              "GPU attendent. Bascule possible sur le PC : docker compose exec api "
                                              "clip gpu mode local (ou hybride).")
                s.commit()


def loop(sf: sessionmaker[Session], interval_s: float | None = None) -> None:
    settings = get_settings()
    client = from_settings()
    if client is None:
        log.info("RunPod non configuré (CF_RUNPOD_API_KEY, CF_RUNPOD_ENDPOINT_ID) : seul le PC calcule")
        return
    dispatcher = Dispatcher(sf, client)
    log.info("répartiteur RunPod prêt (point d'accès %s)", client.endpoint_id)
    while True:
        try:
            dispatcher.tick()
        except Exception:   # base pas encore migrée, connexion perdue… : on retente au tour suivant
            log.exception("répartiteur GPU")
        time.sleep(interval_s or settings.dispatch_interval_s)
```

- [ ] **Étape 5 : démarrer le répartiteur dans le worker-io** — dans `workers/run.py`, `main`, remplacer le bloc
`with ThreadPoolExecutor(settings.io_concurrency + 3) as pool:` par :

```python
    from clipfactory.gpu_dispatch import loop as dispatch_loop

    with ThreadPoolExecutor(settings.io_concurrency + 4) as pool:
        pool.submit(periodic, sf)
        pool.submit(deliver_loop, sf)            # e-mails de la file (Brevo en prod, journaux ailleurs)
        pool.submit(watch, sf)                   # alertes de l'administrateur et ménage des tables de passage
        pool.submit(dispatch_loop, sf)           # calcul GPU : envoi à RunPod selon le mode (clip gpu mode)
        for _ in range(settings.io_concurrency):
            pool.submit(_loop, sf, kinds, handlers, settings.lease_seconds, settings.poll_interval_s)
```

(garder l'import existant de `deliver_loop` et `periodic` juste au-dessus.)

- [ ] **Étape 6 : lancer les tests**

```bash
docker compose run --rm test pytest -q tests/test_runpod_api.py tests/test_gpu_dispatch.py tests/test_gpu_jobs.py \
  tests/test_alerts.py tests/test_worker.py
docker compose restart worker-io && sleep 5 && docker compose logs --since 1m worker-io | grep -i "runpod"
```

Attendu : tests verts ; dans les journaux (sans clé RunPod en développement) : « RunPod non configuré … seul le PC
calcule ».

- [ ] **Étape 7 : commit**

```bash
git add clipfactory/runpod_api.py clipfactory/gpu_dispatch.py clipfactory/workers/run.py tests/gpu_fakes.py \
  tests/test_runpod_api.py tests/test_gpu_dispatch.py
git commit -m "feat(gpu): répartiteur RunPod Serverless dans le worker-io"
```

---
### Tâche 9 : facture RunPod rapprochée, `clip gpu`, `clip runpod check`, `clip usage --runpod`

**Fichiers :**
- Créer : `clipfactory/runpod_billing.py`, `clipfactory/api/admin_gpu.py`, `tests/test_runpod_billing.py`,
  `tests/api/test_admin_gpu.py`
- Modifier : `clipfactory/gpu_dispatch.py`, `clipfactory/api/app.py`, `clipfactory/cli.py`, `tests/test_cli.py`

**Interfaces :**
- Produit (`clipfactory.runpod_billing`) : `sync(sf, client, now=None, days=3) -> int` (jours enregistrés ; montants
  en dollars convertis avec `usd_eur` de `config/costs.yaml`), `report(s, since=None, today=None) -> dict`
  (`{"since", "days": [{day, billed_eur, billed_s, tasks_eur, tasks_s, gap_eur, gap_pct}], "total": {…}}` ; jours
  en UTC ; `since` par défaut : premier jour du mois).
- Produit : `Dispatcher.sync_billing(now)` relit la facture toutes les heures (3 derniers jours).
- Produit (API, jeton d'administration) : `GET /admin/gpu` → `gpu_state.status` ; `PUT /admin/gpu/mode {mode}` →
  état (409 `RunPod non configuré (CF_RUNPOD_API_KEY, CF_RUNPOD_ENDPOINT_ID)` pour runpod/hybride sans clé) ;
  `GET /admin/runpod-billing?since=AAAA-MM-JJ` → `report`.
- Produit (CLI) : `clip gpu mode [runpod|local|hybride]`, `clip gpu status`, `clip runpod check [--ping] [--warm]`,
  `clip usage --runpod [--depuis AAAA-MM-JJ]`.

- [ ] **Étape 1 : tests (ils échouent)**

`tests/test_runpod_billing.py` :

```python
"""Facture RunPod par jour et écart avec la somme des tâches (facture simulée, aucun réseau)."""
from datetime import date, datetime, timezone

import pytest

from clipfactory import costs, runpod_billing
from clipfactory.db.models import RunpodBillingDay, UsageCost
from clipfactory.settings import get_settings
from tests.gpu_fakes import FakeRunPod

NOW = datetime(2026, 10, 3, 15, 0, tzinfo=timezone.utc)


@pytest.fixture
def usd_eur_half(tmp_path, monkeypatch):
    (tmp_path / "costs.yaml").write_text("usd_eur: 0.5\nbrain: {}\n")
    monkeypatch.setenv("CF_CONFIG_DIR", str(tmp_path))
    get_settings.cache_clear()
    costs.load_costs.cache_clear()
    yield
    get_settings.cache_clear()
    costs.load_costs.cache_clear()


def test_sync_sums_records_per_day_and_converts_to_euros(sf, usd_eur_half):
    rp = FakeRunPod()
    rp.billing_records = [
        {"amount": 1.0, "time": "2026-10-02T00:00:00Z", "timeBilledMs": 3_600_000, "endpointId": "ep123"},
        {"amount": 0.5, "time": "2026-10-02T00:00:00Z", "timeBilledMs": 600_000},
        {"amount": 9.0, "time": "2026-10-02T00:00:00Z", "timeBilledMs": 1, "endpointId": "autre"},
        {"amount": 2.0, "time": "2026-10-03T00:00:00Z", "timeBilledMs": 7_200_000, "endpointId": "ep123"},
    ]
    rp.endpoint_id = "ep123"
    assert runpod_billing.sync(sf, rp, NOW) == 2
    assert runpod_billing.sync(sf, rp, NOW) == 2                          # relu chaque heure : mise à jour
    with sf() as s:
        rows = {r.day: r for r in s.query(RunpodBillingDay)}
    assert set(rows) == {date(2026, 10, 2), date(2026, 10, 3)}
    d2 = rows[date(2026, 10, 2)]
    assert (d2.amount_usd, d2.amount_eur, d2.billed_ms) == (1.5, 0.75, 4_200_000)


def test_report_shows_the_gap_with_the_tasks(session):
    session.add(RunpodBillingDay(day=date(2026, 10, 2), amount_usd=2.0, amount_eur=1.72, billed_ms=40_000_000,
                                 fetched_at=NOW))
    for eur, ms, when in ((0.5, 3_000_000, datetime(2026, 10, 2, 9, tzinfo=timezone.utc)),
                          (0.7, 4_000_000, datetime(2026, 10, 2, 23, 30, tzinfo=timezone.utc)),
                          (0.3, 2_000_000, datetime(2026, 10, 3, 1, tzinfo=timezone.utc))):
        session.add(UsageCost(kind="render", duration_ms=ms, worker="runpod", billed_ms=ms, gpu_eur=eur,
                              created_at=when))
    session.add(UsageCost(kind="render", duration_ms=1, worker="local", gpu_eur=5.0,
                          created_at=datetime(2026, 10, 2, 10, tzinfo=timezone.utc)))        # PC : hors facture
    session.commit()
    rep = runpod_billing.report(session, today=date(2026, 10, 3))
    assert rep["since"] == "2026-10-01"
    d2, d3 = rep["days"]
    assert d2 == {"day": "2026-10-02", "billed_eur": 1.72, "billed_s": 40000, "tasks_eur": 1.2, "tasks_s": 7000,
                  "gap_eur": 0.52, "gap_pct": 30.2}
    assert d3["billed_eur"] is None and d3["tasks_eur"] == 0.3 and d3["gap_eur"] is None   # facture pas encore lue
    assert rep["total"] == {"billed_eur": 1.72, "tasks_eur": 1.2, "gap_eur": 0.52, "gap_pct": 30.2}


def test_dispatcher_reads_the_bill_once_an_hour(sf, usd_eur_half):
    from datetime import timedelta

    from clipfactory.gpu_dispatch import Dispatcher
    rp = FakeRunPod()
    rp.endpoint_id = "ep123"
    rp.billing_records = [{"amount": 1.0, "time": "2026-10-03T00:00:00Z", "timeBilledMs": 1000}]
    d = Dispatcher(sf, rp)
    d.sync_billing(NOW)
    rp.billing_records = [{"amount": 3.0, "time": "2026-10-03T00:00:00Z", "timeBilledMs": 1000}]
    d.sync_billing(NOW + timedelta(minutes=30))
    with sf() as s:
        assert s.get(RunpodBillingDay, date(2026, 10, 3)).amount_usd == 1.0
    d.sync_billing(NOW + timedelta(minutes=61))
    with sf() as s:
        assert s.get(RunpodBillingDay, date(2026, 10, 3)).amount_usd == 3.0
    rp.down = True
    d.sync_billing(NOW + timedelta(hours=3))                              # panne : journalisée, sans lever
```

`tests/api/test_admin_gpu.py` :

```python
"""Routes d'administration du calcul GPU : état, mode, facture RunPod."""
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app
from clipfactory.api.deps import get_session
from clipfactory.db.models import RunpodBillingDay
from clipfactory.settings import get_settings


@pytest.fixture
def client(sf, admin_token):
    def override():
        with sf() as s:
            yield s

    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"X-Admin-Token": admin_token})
    app.dependency_overrides.clear()


def test_admin_token_required(sf, admin_token):
    plain = TestClient(app)
    assert plain.get("/admin/gpu").status_code == 403
    assert plain.put("/admin/gpu/mode", json={"mode": "local"}).status_code == 403


def test_status_and_mode(client, monkeypatch):
    assert client.get("/admin/gpu").json()["mode"] == "local"
    r = client.put("/admin/gpu/mode", json={"mode": "runpod"})
    assert r.status_code == 409 and r.json()["detail"] == "RunPod non configuré (CF_RUNPOD_API_KEY, " \
                                                          "CF_RUNPOD_ENDPOINT_ID)"
    assert client.put("/admin/gpu/mode", json={"mode": "turbo"}).status_code == 422
    monkeypatch.setenv("CF_RUNPOD_API_KEY", "rpa_x")
    monkeypatch.setenv("CF_RUNPOD_ENDPOINT_ID", "ep1")
    get_settings.cache_clear()
    r = client.put("/admin/gpu/mode", json={"mode": "hybride"})
    assert r.status_code == 200 and r.json()["mode"] == "hybride" and r.json()["runpod_configured"] is True
    assert client.get("/admin/gpu").json()["mode"] == "hybride"


def test_runpod_billing_route(client, sf):
    with sf() as s:
        s.add(RunpodBillingDay(day=date(2026, 10, 2), amount_usd=1.0, amount_eur=0.86, billed_ms=1000,
                               fetched_at=datetime(2026, 10, 3, tzinfo=timezone.utc)))
        s.commit()
    rep = client.get("/admin/runpod-billing", params={"since": "2026-10-01"}).json()
    assert rep["since"] == "2026-10-01" and rep["days"][0]["billed_eur"] == 0.86
```

`tests/test_cli.py`, ajouter à la fin :

```python
@pytest.fixture
def gpu_api(monkeypatch):
    calls = []
    state = {"mode": "runpod", "initial_mode": "runpod", "ready": 2, "running_local": 1, "local_alive": True,
             "runpod_configured": True, "max_inflight": 3,
             "workers": [{"name": "pc-elies", "kind": "local", "seen_s": 4}],
             "inflight": [{"task_id": 12, "kind": "render", "runpod_id": "rp-abc", "since_s": 35}]}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"null")
        calls.append((request.method, request.url.path, body))
        if request.url.path == "/admin/gpu/mode":
            return httpx.Response(200, json={**state, "mode": body["mode"]})
        if request.url.path == "/admin/gpu":
            return httpx.Response(200, json=state)
        if request.url.path == "/admin/runpod-billing":
            day = {"day": "2026-10-02", "billed_eur": 1.72, "billed_s": 40000, "tasks_eur": 1.2, "tasks_s": 7000,
                   "gap_eur": 0.52, "gap_pct": 30.2}
            return httpx.Response(200, json={"since": "2026-10-01", "days": [day],
                                             "total": {"billed_eur": 1.72, "tasks_eur": 1.2, "gap_eur": 0.52,
                                                       "gap_pct": 30.2}})
        return httpx.Response(404, json={"detail": "inconnu"})

    monkeypatch.setattr(cli, "client", lambda: httpx.Client(transport=httpx.MockTransport(handler),
                                                            base_url="http://test"))
    return calls


def test_gpu_mode_shows_and_sets(gpu_api):
    assert "mode GPU : runpod" in runner.invoke(cli.app, ["gpu", "mode"]).output
    out = runner.invoke(cli.app, ["gpu", "mode", "hybride"])
    assert out.exit_code == 0 and "mode GPU : hybride" in out.output
    assert gpu_api[-1] == ("PUT", "/admin/gpu/mode", {"mode": "hybride"})
    assert runner.invoke(cli.app, ["gpu", "mode", "turbo"]).exit_code == 2


def test_gpu_status(gpu_api):
    out = runner.invoke(cli.app, ["gpu", "status"]).output
    assert "mode GPU : runpod" in out and "prêtes : 2" in out
    assert "pc-elies" in out and "vu il y a 4 s" in out
    assert "tâche 12" in out and "rp-abc" in out and "35 s" in out


def test_usage_runpod_shows_the_gap(gpu_api):
    out = runner.invoke(cli.app, ["usage", "--runpod", "--depuis", "2026-10-01"])
    assert out.exit_code == 0
    assert "2026-10-02" in out.output and "1.72" in out.output and "+0.52" in out.output and "30.2 %" in out.output
    assert gpu_api[-1][1] == "/admin/runpod-billing"


def test_runpod_check(monkeypatch):
    from clipfactory import runpod_api
    from tests.gpu_fakes import FakeRunPod
    rp = FakeRunPod()
    monkeypatch.setattr(runpod_api, "from_settings", lambda: rp)
    out = runner.invoke(cli.app, ["runpod", "check"])
    assert out.exit_code == 0 and "joignable" in out.output and "prêtes 1" in out.output
    out = runner.invoke(cli.app, ["runpod", "check", "--ping"])
    assert out.exit_code == 0 and "NVIDIA L4" in out.output and "stockage : ok" in out.output
    rp.ping_result = {**rp.ping_result, "cuda": False}
    assert runner.invoke(cli.app, ["runpod", "check", "--ping"]).exit_code == 1
    rp.down = True
    assert runner.invoke(cli.app, ["runpod", "check"]).exit_code == 1
    monkeypatch.setattr(runpod_api, "from_settings", lambda: None)
    out = runner.invoke(cli.app, ["runpod", "check"])
    assert out.exit_code == 1 and "CF_RUNPOD_API_KEY" in out.output
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_runpod_billing.py tests/api/test_admin_gpu.py tests/test_cli.py`
— attendu : `ModuleNotFoundError` (`clipfactory.runpod_billing`) et échecs de la CLI.

- [ ] **Étape 3 : `clipfactory/runpod_billing.py`**

```python
"""Rapprochement de la facture RunPod (spec D2 §5) : facture du point d'accès par jour (API de facturation RunPod,
en dollars) relue toutes les heures par le répartiteur, comparée à la somme des coûts des tâches RunPod
(usage_cost.worker = runpod). L'écart vient du temps de chauffe, des démarrages et des tentatives réessayées."""
import logging
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from clipfactory.costs import load_costs
from clipfactory.db.models import RunpodBillingDay, UsageCost
from clipfactory.queue import utcnow
from clipfactory.settings import get_settings

log = logging.getLogger("clipfactory.runpod_billing")


def sync(sf: sessionmaker[Session], client, now: datetime | None = None, days: int = 3) -> int:
    """Relit la facture des `days` derniers jours (UTC) et l'enregistre ; renvoie le nombre de jours lus."""
    now = now or utcnow()
    start = datetime.combine((now - timedelta(days=days)).date(), time.min, tzinfo=timezone.utc)
    per_day: dict[date, list] = defaultdict(lambda: [0.0, 0])
    for rec in client.billing(start, now):
        if rec.get("endpointId") not in (None, "", client.endpoint_id):
            continue
        day = datetime.fromisoformat(str(rec["time"]).replace("Z", "+00:00")).astimezone(timezone.utc).date()
        per_day[day][0] += float(rec.get("amount") or 0)
        per_day[day][1] += int(rec.get("timeBilledMs") or 0)
    usd_eur = load_costs(get_settings().config_dir).usd_eur
    with sf() as s:
        for day, (usd, ms) in per_day.items():
            values = {"amount_usd": usd, "amount_eur": usd * usd_eur, "billed_ms": ms, "fetched_at": now}
            s.execute(insert(RunpodBillingDay).values(day=day, **values)
                      .on_conflict_do_update(index_elements=["day"], set_=values))
        s.commit()
    return len(per_day)


def _pct(gap: float | None, billed: float | None) -> float | None:
    return round(gap / billed * 100, 1) if gap is not None and billed else None


def report(s: Session, since: date | None = None, today: date | None = None) -> dict:
    today = today or utcnow().date()
    since = since or today.replace(day=1)
    billed = {r.day: r for r in s.scalars(select(RunpodBillingDay).where(RunpodBillingDay.day >= since))}
    day_col = func.date(func.timezone("UTC", UsageCost.created_at))
    tasks = {d: (float(eur or 0), int(ms or 0)) for d, eur, ms in s.execute(
        select(day_col, func.sum(UsageCost.gpu_eur), func.sum(UsageCost.billed_ms))
        .where(UsageCost.worker == "runpod", day_col >= since).group_by(day_col))}
    days, total_billed, total_tasks = [], 0.0, 0.0
    for d in sorted(set(billed) | set(tasks)):
        b = billed.get(d)
        t_eur, t_ms = tasks.get(d, (0.0, 0))
        b_eur = b.amount_eur if b is not None else None
        gap = b_eur - t_eur if b_eur is not None else None
        if b_eur is not None:                      # écart total : seulement les jours dont la facture est lue
            total_billed += b_eur
            total_tasks += t_eur
        days.append({"day": d.isoformat(), "billed_eur": round(b_eur, 4) if b_eur is not None else None,
                     "billed_s": round(b.billed_ms / 1000) if b is not None else None,
                     "tasks_eur": round(t_eur, 4), "tasks_s": round(t_ms / 1000),
                     "gap_eur": round(gap, 4) if gap is not None else None, "gap_pct": _pct(gap, b_eur)})
    gap_total = total_billed - total_tasks
    return {"since": since.isoformat(), "days": days,
            "total": {"billed_eur": round(total_billed, 4), "tasks_eur": round(total_tasks, 4),
                      "gap_eur": round(gap_total, 4), "gap_pct": _pct(gap_total, total_billed)}}
```

- [ ] **Étape 4 : relecture horaire** — dans `clipfactory/gpu_dispatch.py`, ajouter `BILLING_EVERY =
timedelta(hours=1)` après `DOWN_ALERT`, et remplacer `sync_billing` par :

```python
    def sync_billing(self, now: datetime) -> None:
        """Relit la facture RunPod au plus une fois par heure (rapprochement de `clip usage --runpod`)."""
        if self.last_billing is not None and now - self.last_billing < BILLING_EVERY:
            return
        self.last_billing = now
        from clipfactory import runpod_billing
        try:
            runpod_billing.sync(self.sf, self.client, now)
        except Exception:      # API de facturation en panne ou format changé : le calcul continue
            log.exception("facture RunPod non relue")
```

- [ ] **Étape 5 : `clipfactory/api/admin_gpu.py`**

```python
"""Routes d'administration du calcul GPU (ligne de commande `clip`, jeton d'administration) : état et mode,
facture RunPod rapprochée ; banc d'essai (tâche 10)."""
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from clipfactory import gpu_state, runpod_billing
from clipfactory.api.deps import SessionDep, require_admin
from clipfactory.settings import get_settings

router = APIRouter(prefix="/admin", dependencies=[Depends(require_admin)])


class ModeIn(BaseModel):
    mode: Literal["runpod", "local", "hybride"]


@router.get("/gpu")
def gpu_status(s: SessionDep) -> dict:
    return gpu_state.status(s)


@router.put("/gpu/mode")
def set_gpu_mode(body: ModeIn, s: SessionDep) -> dict:
    settings = get_settings()
    if body.mode != "local" and not (settings.runpod_api_key and settings.runpod_endpoint_id):
        raise HTTPException(409, "RunPod non configuré (CF_RUNPOD_API_KEY, CF_RUNPOD_ENDPOINT_ID)")
    gpu_state.set_mode(s, body.mode)
    s.commit()
    return gpu_state.status(s)


@router.get("/runpod-billing")
def runpod_bill(s: SessionDep, since: date | None = None) -> dict:
    return runpod_billing.report(s, since)
```

Dans `clipfactory/api/app.py` : `from clipfactory.api.admin_gpu import router as admin_gpu_router  # noqa: E402`
et `app.include_router(admin_gpu_router)` après `app.include_router(admin_router)`.

- [ ] **Étape 6 : CLI** — dans `clipfactory/cli.py` :

1. Ajouter `import time` aux imports du haut et, après les imports, `GPU_MODES = ("runpod", "local", "hybride")`.
2. Dans `usage`, ajouter le paramètre
   `runpod: bool = typer.Option(False, "--runpod", help="facture RunPod par jour et écart avec la somme des tâches")`
   et, juste après `since = …`, le bloc :

```python
    if runpod:
        res = _call("GET", "/admin/runpod-billing", params=since)
        typer.echo(f"RunPod depuis {res['since']} (jours UTC ; facture relue chaque heure par le worker-io)")
        typer.echo(f"{'jour':<10} {'facturé €':>10} {'facturé':>9} {'tâches €':>9} {'tâches':>8} {'écart €':>9} "
                   f"{'écart':>8}")

        def line(label, r):
            billed = f"{r['billed_eur']:.2f}" if r.get("billed_eur") is not None else "-"
            gap = f"{r['gap_eur']:+.2f}" if r.get("gap_eur") is not None else "-"
            pct = f"{r['gap_pct']:.1f} %" if r.get("gap_pct") is not None else "-"
            secs = lambda v: f"{v / 60:.0f} min" if v is not None else "-"   # noqa: E731
            typer.echo(f"{label:<10} {billed:>10} {secs(r.get('billed_s')):>9} {r['tasks_eur']:>9.2f} "
                       f"{secs(r.get('tasks_s')):>8} {gap:>9} {pct:>8}")

        for r in res["days"]:
            line(r["day"], r)
        line("total", res["total"])
        return
```

3. À la fin du fichier :

```python
gpu_app = typer.Typer(help="Calcul GPU : mode (runpod, local, hybride) et état ; dans le conteneur api",
                      no_args_is_help=True)
app.add_typer(gpu_app, name="gpu")


@gpu_app.command("mode")
def gpu_mode(mode: str | None = typer.Argument(None, help="runpod | local | hybride (sans argument : affiche)")) -> None:
    """Mode GPU : runpod (tout sur RunPod), local (PC seul), hybride (PC d'abord, RunPod en renfort ou secours)."""
    if mode is not None and mode not in GPU_MODES:
        typer.echo("mode inconnu : runpod, local ou hybride", err=True)
        raise typer.Exit(2)
    res = _call("GET", "/admin/gpu") if mode is None else _call("PUT", "/admin/gpu/mode", json={"mode": mode})
    typer.echo(f"mode GPU : {res['mode']}")


@gpu_app.command("status")
def gpu_status() -> None:
    """Mode, tâches GPU prêtes, workers vus, tâches en vol sur RunPod."""
    res = _call("GET", "/admin/gpu")
    typer.echo(f"mode GPU : {res['mode']} (initial : {res['initial_mode']}) — tâches prêtes : {res['ready']}, "
               f"en cours sur le PC : {res['running_local']}, RunPod "
               f"{'configuré' if res['runpod_configured'] else 'non configuré'} (au plus {res['max_inflight']})")
    typer.echo("workers vus :" if res["workers"] else "aucun worker distant vu")
    for w in res["workers"]:
        typer.echo(f"  {w['name']:<20} {w['kind']:<7} vu il y a {w['seen_s']} s")
    for j in res["inflight"]:
        typer.echo(f"  tâche {j['task_id']} {j['kind']:<10} RunPod {j['runpod_id']} depuis {j['since_s']} s")


runpod_app = typer.Typer(help="RunPod Serverless ; dans le conteneur api (clé CF_RUNPOD_API_KEY)",
                         no_args_is_help=True)
app.add_typer(runpod_app, name="runpod")


@runpod_app.command("check")
def runpod_check(ping: bool = typer.Option(False, "--ping", help="envoie une tâche de contrôle (démarre une "
                                                                 "machine : quelques centimes)"),
                 warm: bool = typer.Option(False, "--warm", help="avec --ping : charge aussi les modèles (premier "
                                                                 "téléchargement sur le volume réseau)")) -> None:
    """Santé du point d'accès RunPod ; avec --ping, GPU, stockage et modèles vus par une vraie machine."""
    from clipfactory import runpod_api
    client = runpod_api.from_settings()
    if client is None:
        typer.echo("CF_RUNPOD_API_KEY et CF_RUNPOD_ENDPOINT_ID absents (voir docs/runpod.md)", err=True)
        raise typer.Exit(1)
    try:
        h = client.health()
        typer.echo(f"point d'accès {client.endpoint_id} joignable : machines prêtes {h['workers'].get('idle', 0)}, "
                   f"au travail {h['workers'].get('running', 0)} ; travaux en file {h['jobs'].get('inQueue', 0)}, "
                   f"en cours {h['jobs'].get('inProgress', 0)}")
        if not ping:
            return
        typer.echo("tâche de contrôle envoyée (démarrage à froid possible : jusqu'à quelques minutes)…")
        out = client.runsync({"kind": "ping", "warm": warm}, wait_s=300)
    except runpod_api.RunPodUnavailable as e:
        typer.echo(f"RunPod : {e}", err=True)
        raise typer.Exit(1)
    if out.get("status") != "COMPLETED":
        typer.echo(f"contrôle inachevé ({out.get('status')}) : relancer dans une minute (le volume garde les "
                   "modèles déjà téléchargés)", err=True)
        raise typer.Exit(1)
    info = out["output"]["result"]
    typer.echo(f"  GPU : {info.get('gpu') or 'aucun'} (CUDA {'oui' if info.get('cuda') else 'non'})")
    typer.echo(f"  stockage : {'ok' if info.get('storage') else 'injoignable (clé R2 « workers » ?)'}")
    typer.echo(f"  modèles ({info.get('models_dir')}) : {', '.join(info.get('models') or []) or 'aucun'}")
    typer.echo(f"  image : {info.get('revision')} (format {info.get('steps_version')})")
    if not (info.get("cuda") and info.get("storage")):
        raise typer.Exit(1)
```

- [ ] **Étape 7 : lancer les tests**

```bash
docker compose run --rm test pytest -q tests/test_runpod_billing.py tests/api/test_admin_gpu.py tests/test_cli.py \
  tests/test_gpu_dispatch.py
docker compose restart api && docker compose exec api clip gpu status
```

Attendu : tests verts ; `clip gpu status` affiche `mode GPU : local (initial : local)`.

- [ ] **Étape 8 : commit**

```bash
git add clipfactory/runpod_billing.py clipfactory/api/admin_gpu.py clipfactory/api/app.py clipfactory/cli.py \
  clipfactory/gpu_dispatch.py tests/test_runpod_billing.py tests/api/test_admin_gpu.py \
  tests/test_cli.py
git commit -m "feat(gpu): facture RunPod rapprochée, clip gpu et clip runpod check"
```

---
### Tâche 10 : banc d'essai `clip bench`

**Fichiers :**
- Créer : `clipfactory/bench.py`, `tests/test_bench.py`
- Modifier : `clipfactory/api/admin_gpu.py`, `clipfactory/cli.py`, `tests/test_cli.py`

**Interfaces :**
- Produit (`clipfactory.bench`) : `SALE_EUR_PER_CREDIT` (prix publics au 2026-10-03), `BenchRefused`,
  `bench_user(s, email) -> AppUser` (crée ou retrouve un compte technique sans limite ; refuse toute adresse qui ne
  commence pas par `bench` et tout compte existant limité), `start(s, email, upload_key, duration_s, profile,
  title=None) -> Video` (vidéo depuis un envoi du stockage, crédits tracés « sans limite », ingestion en file ;
  empreintes des essais précédents oubliées pour éviter un doublon), `report(s, video_id) -> dict | None`.
- Produit (API) : `POST /admin/bench {email, filename}` → `{user_id, upload_key}` ; `POST /admin/bench/start
  {email, upload_key, duration_s, profile, title}` → 201 `{video_id, credits}` ; `GET /admin/bench/{video_id}` →
  rapport (404 si inconnue) ; 400 avec le message de `BenchRefused`.
- Produit (CLI) : `clip bench FICHIER [--mode runpod|local|hybride] [--compte bench@clipy.fr] [--profil default]
  [--intervalle 15] [--max-heures 4]` — à lancer dans le conteneur `api` ; mode rétabli à la fin.

- [ ] **Étape 1 : tests (ils échouent)** — `tests/test_bench.py` :

```python
"""Banc d'essai : compte technique, vidéo depuis le stockage, rapport temps / coûts / marge."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from clipfactory import bench
from clipfactory.api.app import app
from clipfactory.api.deps import get_session
from clipfactory.db.models import (
    AppUser, Clip, ClipState, CreditEntry, Moment, Task, TaskKind, TaskState, UsageCost, Video, VideoState,
)
from clipfactory.queue import utcnow


@pytest.fixture
def client(sf, profile, store, admin_token):
    def override():
        with sf() as s:
            yield s

    app.dependency_overrides[get_session] = override
    yield TestClient(app, headers={"X-Admin-Token": admin_token})
    app.dependency_overrides.clear()


def test_bench_account_is_technical_and_unlimited(session):
    u = bench.bench_user(session, "Bench@Clipy.fr")
    assert (u.email, u.unlimited, u.notify_clips_ready) == ("bench@clipy.fr", True, False)
    assert u.email_verified_at is not None and bench.bench_user(session, "bench@clipy.fr").id == u.id
    with pytest.raises(bench.BenchRefused, match="bench"):
        bench.bench_user(session, "elieshariate@outlook.fr")            # jamais le compte réel
    session.add(AppUser(email="bench2@clipy.fr", password_hash="x", username="benchdeux"))
    session.flush()
    with pytest.raises(bench.BenchRefused, match="sans limite"):
        bench.bench_user(session, "bench2@clipy.fr")


def test_prepare_then_start_creates_the_video(client, sf, store):
    prep = client.post("/admin/bench", json={"email": "bench@clipy.fr", "filename": "reference.mp4"}).json()
    assert prep["upload_key"].startswith(f"uploads/{prep['user_id']}/") and prep["upload_key"].endswith(".mp4")
    store.put_bytes(prep["upload_key"], b"video")
    body = {"email": "bench@clipy.fr", "upload_key": prep["upload_key"], "duration_s": 3600.5,
            "profile": "default", "title": "reference.mp4"}
    r = client.post("/admin/bench/start", json=body)
    assert r.status_code == 201 and r.json()["credits"] == 61
    with sf() as s:
        v = s.get(Video, r.json()["video_id"])
        assert (v.source_path, v.owner_id, v.credits_reserved, v.title) == (prep["upload_key"], prep["user_id"], 61,
                                                                           "reference.mp4")
        assert [t.kind for t in s.query(Task)] == ["ingest"]
        assert [(e.kind, e.delta) for e in s.query(CreditEntry)] == [("usage_unlimited", -61)]


def test_start_refusals(client, store):
    prep = client.post("/admin/bench", json={"email": "bench@clipy.fr", "filename": "ref.mp4"}).json()
    body = {"email": "bench@clipy.fr", "upload_key": prep["upload_key"], "duration_s": 60, "profile": "default"}
    r = client.post("/admin/bench/start", json=body)                           # fichier pas encore envoyé
    assert r.status_code == 400 and "absent du stockage" in r.json()["detail"]
    r = client.post("/admin/bench/start", json={**body, "upload_key": "uploads/999/" + "a" * 32 + ".mp4"})
    assert r.status_code == 400 and "clé d'envoi" in r.json()["detail"]
    assert client.post("/admin/bench", json={"email": "bench@clipy.fr", "filename": "ref.gif"}).status_code == 415
    r = client.post("/admin/bench", json={"email": "moi@clipy.fr", "filename": "ref.mp4"})
    assert r.status_code == 400


def test_a_second_run_is_not_a_duplicate(client, sf, store):
    with sf() as s:
        u = bench.bench_user(s, "bench@clipy.fr")
        s.add(Video(source_path="x", profile_id=1, owner_id=u.id, sha256="f" * 64, state=VideoState.DONE))
        s.commit()
    prep = client.post("/admin/bench", json={"email": "bench@clipy.fr", "filename": "ref.mp4"}).json()
    store.put_bytes(prep["upload_key"], b"video")
    client.post("/admin/bench/start", json={"email": "bench@clipy.fr", "upload_key": prep["upload_key"],
                                            "duration_s": 60, "profile": "default"})
    with sf() as s:
        assert s.query(Video).filter(Video.sha256.isnot(None)).count() == 0


def test_report_gives_times_costs_and_margins(session, profile):
    u = bench.bench_user(session, "bench@clipy.fr")
    v = Video(source_path="k", profile_id=profile.id, owner_id=u.id, duration_s=3600, credits_reserved=60,
              state=VideoState.DONE, created_at=utcnow() - timedelta(minutes=30))
    session.add(v)
    session.flush()
    m = Moment(video_id=v.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="", flags=[],
               selected=True, prompt_version="v")
    session.add_all([Clip(video_id=v.id, moment=m, start_s=0, end_s=30, state=ClipState.TO_REVIEW)])
    session.flush()
    for kind, ms, worker, billed, gpu, brain in (("transcribe", 400_000, "runpod", 380_000, 0.06, 0.0),
                                                 ("select", 90_000, "local", None, 0.0, 0.30),
                                                 ("render", 60_000, "runpod", 50_000, 0.01, 0.0),
                                                 ("render", 70_000, "local", None, 0.0, 0.0)):
        t = Task(kind=kind, video_id=v.id, state=TaskState.DONE, duration_ms=ms, finished_at=utcnow())
        session.add(t)
        session.flush()
        session.add(UsageCost(task_id=t.id, video_id=v.id, kind=kind, duration_ms=ms, worker=worker,
                              billed_ms=billed, gpu_eur=gpu, brain_eur=brain))
    session.commit()
    r = bench.report(session, v.id)
    assert (r["state"], r["source_min"], r["credits"], r["clips"]) == ("done", 60.0, 60, 1)
    assert 1700 < r["wall_s"] < 1900
    assert [st["kind"] for st in r["stages"]] == ["transcribe", "select", "render"]
    render = r["stages"][2]
    assert (render["tasks"], render["seconds"], render["billed_s"], render["workers"]) == (2, 130.0, 50.0,
                                                                                         ["local", "runpod"])
    assert r["total_eur"] == pytest.approx(0.37) and r["eur_per_credit"] == pytest.approx(0.37 / 60)
    assert r["eur_per_source_min"] == pytest.approx(0.37 / 60)
    pro = next(o for o in r["sale"] if o["offer"].startswith("Pro"))
    assert pro["margin"] == pytest.approx(1 - (0.37 / 60) / (79 / 2000))
    assert bench.report(session, 999_999) is None
```

`tests/test_cli.py`, ajouter :

```python
def test_bench_sends_the_file_waits_and_restores_the_mode(monkeypatch, tmp_path):
    from clipfactory import blobstore
    calls, sent, polls = [], [], iter(["processing", "done"])
    report = {"video_id": 5, "state": "done", "error": None, "source_min": 60.0, "credits": 60, "clips": 7,
              "wall_s": 1500, "gpu_eur": 0.2, "brain_eur": 0.3, "total_eur": 0.5,
              "eur_per_source_min": 0.0083, "eur_per_credit": 0.0083,
              "stages": [{"kind": "transcribe", "tasks": 1, "seconds": 400.0, "billed_s": 380.0, "gpu_eur": 0.06,
                          "brain_eur": 0.0, "workers": ["runpod"]}],
              "sale": [{"offer": "Pro 79 €/2000", "eur_per_credit": 0.0395, "margin": 0.79}]}

    def handler(request):
        body = json.loads(request.content or b"null")
        calls.append((request.method, request.url.path, body))
        path = request.url.path
        if path == "/admin/bench":
            return httpx.Response(200, json={"user_id": 3, "upload_key": "uploads/3/" + "a" * 32 + ".mp4"})
        if path == "/admin/gpu":
            return httpx.Response(200, json={"mode": "local"})
        if path == "/admin/gpu/mode":
            return httpx.Response(200, json={"mode": body["mode"]})
        if path == "/admin/bench/start":
            return httpx.Response(201, json={"video_id": 5, "credits": 60})
        if path == "/videos/5":
            return httpx.Response(200, json={"id": 5, "state": next(polls)})
        if path == "/admin/bench/5":
            return httpx.Response(200, json=report)
        return httpx.Response(404, json={"detail": path})

    monkeypatch.setattr(cli, "client", lambda: httpx.Client(transport=httpx.MockTransport(handler),
                                                            base_url="http://test"))
    monkeypatch.setattr(cli, "_probe_duration", lambda path: 3600.0)
    monkeypatch.setattr(blobstore, "put_file", lambda key, path, content_type=None: sent.append((key, path.name)))
    src = tmp_path / "reference.mp4"
    src.write_bytes(b"x")
    out = runner.invoke(cli.app, ["bench", str(src), "--mode", "runpod", "--intervalle", "0"])
    assert out.exit_code == 0, out.output
    assert sent == [("uploads/3/" + "a" * 32 + ".mp4", "reference.mp4")]
    modes = [c[2]["mode"] for c in calls if c[1] == "/admin/gpu/mode"]
    assert modes == ["runpod", "local"]                                         # mode rétabli
    assert "0.0083 €/crédit" in out.output and "Pro 79 €/2000" in out.output and "79 %" in out.output
    assert "transcribe" in out.output and "runpod" in out.output


def test_bench_refuses_a_missing_file(monkeypatch):
    assert runner.invoke(cli.app, ["bench", "/nulle/part.mp4"]).exit_code == 1
```

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_bench.py tests/test_cli.py` — attendu : `ImportError`
(`clipfactory.bench`) et échecs de la CLI.

- [ ] **Étape 3 : `clipfactory/bench.py`**

```python
"""Banc d'essai (`clip bench`, spec D2 §5) : une vidéo de référence traitée sur un compte technique sans limite,
puis temps par étape, coût total, coût par minute de source et par crédit, comparés au prix de vente."""
import secrets
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from clipfactory import blobstore, credits
from clipfactory.accounts import hash_password, normalize_email
from clipfactory.db.models import AppUser, Clip, ClipState, Profile, Task, TaskKind, UsageCost, Video
from clipfactory.queue import enqueue, utcnow
from clipfactory.storage import UPLOAD_ID_RE
from clipfactory.usernames import suggest_username

# prix publics au 2026-10-03 (TVA non applicable) : formules mensuelles et plus gros pack
SALE_EUR_PER_CREDIT = {
    "Découverte 9 €/120": 9 / 120,
    "Clippeur 29 €/600": 29 / 600,
    "Pro 79 €/2000": 79 / 2000,
    "Pack 1500 54,99 €": 54.99 / 1500,
}
ORDER = [k.value for k in (TaskKind.INGEST, TaskKind.TRANSCRIBE, TaskKind.SELECT, TaskKind.METADATA,
                           TaskKind.REFINE, TaskKind.ANALYZE, TaskKind.RENDER, TaskKind.QA)]


class BenchRefused(Exception):
    """Demande de banc d'essai refusée (compte non technique, fichier absent…)."""


def bench_user(s: Session, email: str) -> AppUser:
    email = normalize_email(email)
    if not email.split("@")[0].startswith("bench"):
        raise BenchRefused("compte technique seulement : adresse bench…@… (jamais un compte réel)")
    user = s.scalar(select(AppUser).where(AppUser.email == email))
    if user is None:
        taken = lambda name: s.scalar(select(AppUser.id).where(AppUser.username == name)) is not None  # noqa: E731
        user = AppUser(email=email, password_hash=hash_password(secrets.token_urlsafe(32)),
                       username=suggest_username("bench", taken), email_verified_at=utcnow(), unlimited=True,
                       notify_clips_ready=False)
        s.add(user)
        s.flush()
    elif not user.unlimited:
        raise BenchRefused(f"{email} n'est pas un compte sans limite : choisir un autre compte technique")
    return user


def start(s: Session, email: str, upload_key: str, duration_s: float, profile_name: str,
          title: str | None = None) -> Video:
    user = bench_user(s, email)
    prefix = f"uploads/{user.id}/"
    if not upload_key.startswith(prefix) or not UPLOAD_ID_RE.match(upload_key[len(prefix):]):
        raise BenchRefused("clé d'envoi invalide : relancer clip bench")
    if not blobstore.exists(upload_key):
        raise BenchRefused("fichier absent du stockage : relancer clip bench")
    profile = s.scalar(select(Profile).where(Profile.name == profile_name))
    if profile is None:
        raise BenchRefused(f"profil inconnu : {profile_name}")
    # un banc relancé sur la même vidéo ne doit pas finir en doublon : empreintes des essais précédents oubliées
    s.execute(update(Video).where(Video.owner_id == user.id).values(sha256=None))
    minutes = credits.minutes_for(duration_s)
    video = Video(source_path=upload_key, profile_id=profile.id, owner_id=user.id, credits_reserved=minutes,
                  title=title or upload_key.rsplit("/", 1)[-1])
    s.add(video)
    s.flush()
    credits.reserve(s, user, video, minutes)     # compte sans limite : trace seulement
    enqueue(s, TaskKind.INGEST, video_id=video.id)
    return video


def report(s: Session, video_id: int) -> dict | None:
    video = s.get(Video, video_id)
    if video is None:
        return None
    clip_ids = select(Clip.id).where(Clip.video_id == video_id)
    tasks = s.scalars(select(Task).where(or_(Task.video_id == video_id, Task.clip_id.in_(clip_ids)))).all()
    rows = s.scalars(select(UsageCost).where(UsageCost.video_id == video_id)).all()
    stages: dict[str, dict] = {}

    def stage(kind: str) -> dict:
        return stages.setdefault(kind, {"kind": kind, "tasks": 0, "seconds": 0.0, "billed_s": 0.0, "gpu_eur": 0.0,
                                        "brain_eur": 0.0, "workers": set()})

    for t in tasks:
        st = stage(t.kind)
        st["tasks"] += 1
        st["seconds"] += (t.duration_ms or 0) / 1000
    for c in rows:
        st = stage(c.kind)
        st["billed_s"] += (c.billed_ms or 0) / 1000
        st["gpu_eur"] += c.gpu_eur
        st["brain_eur"] += c.brain_eur
        st["workers"].add(c.worker)
    ordered = sorted(stages.values(), key=lambda st: ORDER.index(st["kind"]) if st["kind"] in ORDER else 99)
    for st in ordered:
        st["workers"] = sorted(st["workers"])
        for k in ("seconds", "billed_s"):
            st[k] = round(st[k], 1)
        for k in ("gpu_eur", "brain_eur"):
            st[k] = round(st[k], 4)
    finished = [t.finished_at for t in tasks if t.finished_at is not None]
    wall_s = (max(finished) - video.created_at).total_seconds() if finished else None
    gpu, brain = sum(c.gpu_eur for c in rows), sum(c.brain_eur for c in rows)
    total = gpu + brain
    source_min = (video.duration_s or 0) / 60
    per_credit = total / video.credits_reserved if video.credits_reserved else None
    clips = len(s.scalars(select(Clip.id).where(Clip.video_id == video_id,
                                                Clip.state != ClipState.AUTO_REJECTED)).all())
    return {"video_id": video.id, "state": video.state, "error": video.error, "source_min": round(source_min, 2),
            "credits": video.credits_reserved, "clips": clips, "wall_s": round(wall_s) if wall_s is not None else None,
            "stages": ordered, "gpu_eur": round(gpu, 4), "brain_eur": round(brain, 4), "total_eur": round(total, 4),
            "eur_per_source_min": total / source_min if source_min else None, "eur_per_credit": per_credit,
            "sale": [{"offer": name, "eur_per_credit": price,
                      "margin": 1 - per_credit / price if per_credit is not None else None}
                     for name, price in SALE_EUR_PER_CREDIT.items()]}
```

- [ ] **Étape 4 : routes** — dans `clipfactory/api/admin_gpu.py` :

1. Imports : ajouter `import uuid`, `from pathlib import Path`, `from pydantic import Field`, `from clipfactory import
   bench` et `from clipfactory.storage import UPLOAD_EXTS, upload_key`.
2. À la fin :

```python
class BenchIn(BaseModel):
    email: str = "bench@clipy.fr"
    filename: str = Field(min_length=1, max_length=255)


class BenchStartIn(BaseModel):
    email: str = "bench@clipy.fr"
    upload_key: str = Field(max_length=200)
    duration_s: float = Field(gt=0)
    profile: str = "default"
    title: str | None = Field(None, max_length=255)


@router.post("/bench")
def bench_prepare(body: BenchIn, s: SessionDep) -> dict:
    """Compte technique et clé d'envoi : la commande envoie ensuite le fichier dans le stockage."""
    ext = Path(body.filename).suffix.lower().lstrip(".")
    if ext not in UPLOAD_EXTS:
        raise HTTPException(415, f"format refusé (accepté : {', '.join(UPLOAD_EXTS)})")
    try:
        user = bench.bench_user(s, body.email)
    except bench.BenchRefused as e:
        raise HTTPException(400, str(e)) from None
    s.commit()
    return {"user_id": user.id, "upload_key": upload_key(user.id, f"{uuid.uuid4().hex}.{ext}")}


@router.post("/bench/start", status_code=201)
def bench_start(body: BenchStartIn, s: SessionDep) -> dict:
    try:
        video = bench.start(s, body.email, body.upload_key, body.duration_s, body.profile, body.title)
    except bench.BenchRefused as e:
        raise HTTPException(400, str(e)) from None
    s.commit()
    return {"video_id": video.id, "credits": video.credits_reserved}


@router.get("/bench/{video_id}")
def bench_report(video_id: int, s: SessionDep) -> dict:
    rep = bench.report(s, video_id)
    if rep is None:
        raise HTTPException(404, "vidéo inconnue")
    return rep
```

- [ ] **Étape 5 : CLI** — dans `clipfactory/cli.py` :

```python
def _probe_duration(path: Path) -> float:
    from clipfactory.media import probe
    return probe(path).duration


def _print_bench(r: dict) -> None:
    typer.echo(f"vidéo {r['video_id']} — {r['state']}{' — ' + r['error'] if r.get('error') else ''}")
    wall = f"{r['wall_s'] / 60:.1f} min" if r.get("wall_s") is not None else "-"
    typer.echo(f"source {r['source_min']:.1f} min, {r['credits']} crédits, {r['clips']} clips, durée totale {wall}")
    typer.echo(f"  {'étape':<11} {'tâches':>6} {'temps':>9} {'facturé':>9} {'GPU €':>8} {'cerveau €':>9}  machines")
    for st in r["stages"]:
        typer.echo(f"  {st['kind']:<11} {st['tasks']:>6} {st['seconds'] / 60:>7.1f}mn {st['billed_s'] / 60:>7.1f}mn "
                   f"{st['gpu_eur']:>8.4f} {st['brain_eur']:>9.4f}  {', '.join(st['workers']) or '-'}")
    typer.echo(f"coût total {r['total_eur']:.4f} € (GPU {r['gpu_eur']:.4f} €, cerveau {r['brain_eur']:.4f} €)")
    if r.get("eur_per_credit") is not None:
        typer.echo(f"  {r['eur_per_source_min']:.4f} €/min de source — {r['eur_per_credit']:.4f} €/crédit")
    for o in r["sale"]:
        margin = f"{o['margin'] * 100:.0f} %" if o.get("margin") is not None else "-"
        typer.echo(f"  {o['offer']:<20} prix {o['eur_per_credit']:.4f} €/crédit → marge {margin}")
    typer.echo("(facture RunPod réelle, temps de chauffe compris : clip usage --runpod le lendemain)")


@app.command()
def bench(fichier: Path = typer.Argument(..., help="vidéo de référence (dans le conteneur api)"),
          mode: str | None = typer.Option(None, "--mode", help="runpod | local | hybride pendant l'essai "
                                                                "(rétabli à la fin)"),
          compte: str = typer.Option("bench@clipy.fr", "--compte", help="compte technique sans limite"),
          profil: str = typer.Option("default", "--profil"),
          intervalle: float = typer.Option(15.0, "--intervalle", help="secondes entre deux relevés"),
          max_heures: float = typer.Option(4.0, "--max-heures")) -> None:
    """Banc d'essai : traite FICHIER sur un compte technique sans limite, puis affiche temps par étape, coût total,
    coût par minute de source et par crédit, et la marge de chaque offre."""
    if not fichier.is_file():
        typer.echo(f"fichier introuvable : {fichier}", err=True)
        raise typer.Exit(1)
    if mode is not None and mode not in GPU_MODES:
        typer.echo("mode inconnu : runpod, local ou hybride", err=True)
        raise typer.Exit(2)
    from clipfactory import blobstore
    duration = _probe_duration(fichier)
    prep = _call("POST", "/admin/bench", json={"email": compte, "filename": fichier.name})
    typer.echo(f"envoi de {fichier.name} ({fichier.stat().st_size / 1e6:.0f} Mo, {duration / 60:.1f} min) dans le "
               "stockage…")
    blobstore.put_file(prep["upload_key"], fichier)
    previous = None
    if mode is not None:
        previous = _call("GET", "/admin/gpu")["mode"]
        _call("PUT", "/admin/gpu/mode", json={"mode": mode})
    try:
        v = _call("POST", "/admin/bench/start", json={"email": compte, "upload_key": prep["upload_key"],
                                                      "duration_s": duration, "profile": profil,
                                                      "title": fichier.name})
        typer.echo(f"vidéo {v['video_id']} en file ({v['credits']} crédits tracés, compte sans limite)")
        deadline = time.monotonic() + max_heures * 3600
        while _call("GET", f"/videos/{v['video_id']}")["state"] not in ("done", "no_clips", "failed", "duplicate"):
            if time.monotonic() > deadline:
                typer.echo(f"pas fini après {max_heures:g} h : clip status {v['video_id']}", err=True)
                raise typer.Exit(1)
            time.sleep(intervalle)
    finally:
        if previous is not None and previous != mode:
            _call("PUT", "/admin/gpu/mode", json={"mode": previous})
            typer.echo(f"mode GPU rétabli : {previous}")
    r = _call("GET", f"/admin/bench/{v['video_id']}")
    _print_bench(r)
    if r["state"] != "done":
        raise typer.Exit(1)
```

- [ ] **Étape 6 : lancer les tests**

`docker compose run --rm test pytest -q tests/test_bench.py tests/test_cli.py tests/api/test_admin_gpu.py` —
attendu : tout passe.

- [ ] **Étape 7 : commit**

```bash
git add clipfactory/bench.py clipfactory/api/admin_gpu.py clipfactory/cli.py tests/test_bench.py tests/test_cli.py
git commit -m "feat(gpu): banc d'essai clip bench (temps, coût par minute et par crédit)"
```

---
### Tâche 11 : image `clipy-gpu`, worker du PC, CI et retrait du pont provisoire

**Fichiers :**
- Créer : `docker/gpu.prod.Dockerfile`, `compose.gpu.yaml`, `.env.gpu.example`
- Modifier : `pyproject.toml`, `.env.prod.example`, `compose.prod.yaml` (commentaire d'en-tête), `.gitignore`,
  `scripts/deploy-remote.sh`, `scripts/check-deploy.sh`, `scripts/test.sh`, `.github/workflows/images.yml`,
  `tests/test_deploy_files.py`, `tests/test_deploy_scripts.py`, `tests/test_script_tests.py`
- Supprimer : `deploy/compose.tunnel.yaml`

**Interfaces :**
- Produit : image `ghcr.io/eliesi/clipy-gpu:<sha>` (+ `latest`), construite par le workflow « Images » sur `main` ;
  point d'entrée par défaut `python -m clipfactory.workers.runpod_handler` ; même image pour le PC avec la commande
  `python -m clipfactory.workers.run gpu` et `CF_WORKER_REMOTE=1`. Argument de construction `CLIPY_REVISION`
  (affiché par `clip runpod check --ping`).
- Produit : `compose.gpu.yaml` (projet `clipy-gpu`, service `worker-gpu`, secrets dans `.env.gpu`, aucune base) ;
  `.env.gpu.example`.
- Produit : `deploy-remote.sh` supprime `compose.tunnel.yaml` s'il existe encore sur le VPS et recrée `db` sans port
  publié ; plus aucune référence au pont dans les scripts.
- Produit : extra `runpod = ["runpod>=1.12,<2"]` dans `pyproject.toml`.

- [ ] **Étape 1 : tests (ils échouent)**

`tests/test_deploy_files.py` :

1. Dans `test_secrets_never_tracked`, remplacer `assert ".env.prod" in ignored and ".env.gpu-prod" in ignored` par

```python
    assert ".env.prod" in ignored and "\n.env.gpu\n" in ignored and ".env.gpu-prod" not in ignored
```

2. Ajouter :

```python
def test_gpu_worker_of_the_pc_has_no_database():
    gpu = yaml.safe_load((ROOT / "compose.gpu.yaml").read_text(encoding="utf-8"))
    assert set(gpu["services"]) == {"worker-gpu"}
    svc = gpu["services"]["worker-gpu"]
    assert svc["env_file"] == [".env.gpu"] and svc["environment"]["CF_WORKER_REMOTE"] == "1"
    assert svc["command"] == "python -m clipfactory.workers.run gpu" and "ports" not in svc
    assert svc["build"]["dockerfile"] == "docker/gpu.prod.Dockerfile"
    lines = (ROOT / ".env.gpu.example").read_text(encoding="utf-8").splitlines()
    values = dict(l.split("=", 1) for l in lines if l and not l.startswith("#"))
    assert not any(k.startswith(("CF_DATABASE", "POSTGRES")) for k in values)
    assert values["CF_WORKER_REMOTE"] == "1" and values["CF_API_URL"] == "https://clipy.fr/backend"
    assert values["CF_WORKER_TOKEN"] == "" and values["CF_S3_SECRET_ACCESS_KEY"] == ""
    assert values["CF_S3_BUCKET"] == "clipy-prod"


def test_gpu_image_is_the_runpod_worker():
    text = (ROOT / "docker" / "gpu.prod.Dockerfile").read_text(encoding="utf-8")
    assert '".[gpu,runpod]"' in text and "COPY config ./config" in text
    assert 'CMD ["python", "-m", "clipfactory.workers.runpod_handler"]' in text
    assert "CF_DATABASE_URL" not in text and ".env" not in text.replace('CF_ENV_FILE=""', "")
    images = (ROOT / ".github" / "workflows" / "images.yml").read_text(encoding="utf-8")
    assert "docker/gpu.prod.Dockerfile" in images and "clipy-gpu" in images


def test_env_prod_example_lists_gpu_settings():
    lines = (ROOT / ".env.prod.example").read_text(encoding="utf-8").splitlines()
    values = dict(l.split("=", 1) for l in lines if l and not l.startswith("#"))
    assert values["CF_GPU_MODE"] == "runpod" and values["CF_RUNPOD_MAX_INFLIGHT"] == "3"
    assert values["CF_RUNPOD_API_KEY"] == values["CF_RUNPOD_ENDPOINT_ID"] == values["CF_WORKER_TOKEN_LOCAL"] == ""
    assert values["CF_RUNPOD_EUR_PER_SECOND"] == "0.000165"
```

3. Dans `test_services_ports_and_images`, la ligne `assert "minio" not in text and "worker-gpu" not in text …`
   reste vraie : ne pas la changer.

`tests/test_deploy_scripts.py` : remplacer `test_tunnel_override_binds_loopback_only` par

```python
def test_temporary_database_bridge_is_gone():
    assert not (ROOT / "deploy" / "compose.tunnel.yaml").exists()
    remote = (SCRIPTS / "deploy-remote.sh").read_text(encoding="utf-8")
    assert "FILES+=(-f compose.tunnel.yaml)" not in remote
    assert "rm -f compose.tunnel.yaml" in remote and "up -d --wait db" in remote
```

Si un autre test de D4 dans ce fichier crée `compose.tunnel.yaml` pour vérifier son ajout à `COMPOSE_FILE`, le
remplacer par la vérification inverse (fichier supprimé, `COMPOSE_FILE=compose.prod.yaml`, appel `up -d --wait db`
dans le journal du faux `docker`).

`tests/test_script_tests.py` : dans la liste paramétrée de `test_deploy_change_checks_deploy_files`, ajouter
`"compose.gpu.yaml"`, `".env.gpu.example"` et `"docker/gpu.prod.Dockerfile"`.

- [ ] **Étape 2 : lancer pour voir échouer**

`docker compose run --rm test pytest -q tests/test_deploy_files.py tests/test_deploy_scripts.py
tests/test_script_tests.py` — attendu : échecs (fichiers absents, pont présent).

- [ ] **Étape 3 : dépendance** — dans `pyproject.toml`, `[project.optional-dependencies]`, ajouter :

```toml
runpod = ["runpod>=1.12,<2"]     # SDK RunPod Serverless : image GPU de production seulement
```

- [ ] **Étape 4 : `docker/gpu.prod.Dockerfile`**

```dockerfile
# Image GPU de production (clipy-gpu, publiée sur GHCR par GitHub Actions) : point d'entrée RunPod Serverless par
# défaut ; le PC la lance avec `python -m clipfactory.workers.run gpu` et CF_WORKER_REMOTE=1 (compose.gpu.yaml).
# Aucun accès à la base : entrées par RunPod ou l'API des workers, fichiers par R2 (clé « workers »).
FROM nvidia/cuda:12.8.0-cudnn-runtime-ubuntu24.04
ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-venv ffmpeg fonts-montserrat fonts-dejavu-core fonts-urw-base35 fontconfig \
      libgl1 libglib2.0-0 curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN python3 -m venv /venv
ENV PATH=/venv/bin:$PATH YOLO_CONFIG_DIR=/tmp/Ultralytics
# torch cu128 d'abord : GPU récents (RTX 50xx du PC) et L4 de RunPod (pilote CUDA ≥ 12.8 exigé sur l'hôte)
RUN pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
WORKDIR /app
COPY pyproject.toml ./
COPY clipfactory ./clipfactory
RUN pip install -e ".[gpu,runpod]"
COPY config ./config
ARG CLIPY_REVISION=dev
ENV CLIPY_REVISION=$CLIPY_REVISION CF_ENV_FILE="" CF_WORK_DIR=/tmp/clipfactory/work CF_CACHE_DIR=/tmp/clipfactory/cache
CMD ["python", "-m", "clipfactory.workers.runpod_handler"]
```

- [ ] **Étape 5 : worker du PC** — `compose.gpu.yaml` :

```yaml
# Worker GPU du PC branché sur la production (spec D2) : aucune base ; tâches par l'API
# (https://clipy.fr/backend/workers, jeton), fichiers par R2 (clé « workers »). Secrets : .env.gpu (modèle
# .env.gpu.example, jamais commité). Lancer : docker compose -f compose.gpu.yaml up -d --build
# Arrêter d'abord le worker-gpu de développement (docker compose stop worker-gpu) : lui travaille pour la base locale.
name: clipy-gpu

services:
  worker-gpu:
    build: {context: ., dockerfile: docker/gpu.prod.Dockerfile}
    image: clipy-gpu:local
    env_file: [.env.gpu]
    environment:
      CF_WORKER_REMOTE: "1"
      CF_MODELS_DIR: /models
      HF_HOME: /models/hf
      NVIDIA_DRIVER_CAPABILITIES: compute,video,utility
    command: python -m clipfactory.workers.run gpu
    volumes: ["gpu-models:/models", "gpu-work:/tmp/clipfactory"]
    deploy:
      resources:
        reservations:
          devices: [{driver: nvidia, count: all, capabilities: [gpu]}]
    restart: unless-stopped

volumes:
  gpu-models: {}
  gpu-work: {}
```

`.env.gpu.example` :

```
# Modèle de .env.gpu (PC seulement, jamais commité) : worker GPU du PC branché sur la production.
# Aucune variable de base de données : le worker n'y a jamais accès. Voir docs/runpod.md (« Le PC »).
CF_WORKER_REMOTE=1
CF_API_URL=https://clipy.fr/backend
# Même valeur que CF_WORKER_TOKEN_LOCAL dans /srv/clipy/.env.prod (openssl rand -hex 32)
CF_WORKER_TOKEN=
CF_WORKER_NAME=pc-elies
# Clé R2 « workers » (Object Read & Write, limitée au bucket clipy-prod), distincte de celle de l'API
CF_S3_ENDPOINT=https://ID_DU_COMPTE.eu.r2.cloudflarestorage.com
CF_S3_REGION=auto
CF_S3_BUCKET=clipy-prod
CF_S3_ACCESS_KEY_ID=
CF_S3_SECRET_ACCESS_KEY=
```

- [ ] **Étape 6 : production** —

1. `.env.prod.example`, à la fin :

```
# Calcul GPU (docs/runpod.md) : runpod (défaut) | local (PC seul) | hybride ; changeable à chaud : clip gpu mode
CF_GPU_MODE=runpod
CF_RUNPOD_API_KEY=
CF_RUNPOD_ENDPOINT_ID=
CF_RUNPOD_MAX_INFLIGHT=3
# L4 ≈ 0,69 $/h : coût d'une tâche = executionTime RunPod × ce tarif (en euros par seconde)
CF_RUNPOD_EUR_PER_SECOND=0.000165
# Jeton du worker GPU du PC (openssl rand -hex 32, 32 caractères minimum) ; le même dans .env.gpu du PC
CF_WORKER_TOKEN_LOCAL=
```

2. `compose.prod.yaml`, troisième ligne du commentaire d'en-tête : remplacer « Pas de serveur S3 (R2), pas de worker
   GPU (D2), aucun port hors 80/443. » par « Pas de serveur S3 (R2) ; calcul GPU hors du VPS : RunPod (répartiteur
   du worker-io) ou PC (API /workers) ; aucun port hors 80/443. »
3. `.gitignore` : remplacer les lignes

```
# Secrets de production (sur le VPS seulement) et du worker GPU branché sur la prod (PC, provisoire jusqu'à D2)
.env.prod
.env.gpu-prod
```

par

```
# Secrets de production (VPS seulement) et du worker GPU du PC branché sur la prod (compose.gpu.yaml)
.env.prod
.env.gpu
```

- [ ] **Étape 7 : retrait du pont provisoire**

1. `git rm deploy/compose.tunnel.yaml`.
2. Dans `scripts/deploy-remote.sh`, supprimer la ligne
   `if [ -f compose.tunnel.yaml ]; then FILES+=(-f compose.tunnel.yaml); COMPOSE_FILE_VALUE+=":compose.tunnel.yaml"; fi`
   et, juste après la définition de `dc() { … }`, ajouter :

```bash
# pont provisoire de D4 (PostgreSQL publié pour le worker GPU du PC) : retiré par D2, la base n'est plus exposée
if [ -f compose.tunnel.yaml ]; then
  echo "→ retrait du pont provisoire compose.tunnel.yaml (base de nouveau fermée)"
  rm -f compose.tunnel.yaml
  dc up -d --wait db
fi
```

3. `scripts/check-deploy.sh` : après la validation de `compose.prod.yaml`, ajouter :

```bash
cp compose.gpu.yaml "$tmp/compose.gpu.yaml"
cp .env.gpu.example "$tmp/.env.gpu"
docker compose --project-directory "$tmp" -f "$tmp/compose.gpu.yaml" config --quiet
echo "compose.gpu.yaml : valide"
```

4. `scripts/test.sh` : dans `DEPLOY_RE`, ajouter `compose\.gpu\.yaml$|\.env\.gpu\.example$|` après
   `compose\.prod\.yaml$|` (`docker/gpu.prod.Dockerfile` est déjà couvert par `docker/[a-z]+\.prod\.Dockerfile$`).

- [ ] **Étape 8 : CI** — dans `.github/workflows/images.yml`, ajouter un second travail au même niveau que `build` :

```yaml
  gpu:
    name: clipy-gpu
    runs-on: ubuntu-24.04
    timeout-minutes: 90
    steps:
      - name: Place sur le disque (image CUDA + torch ≈ 12 Go)
        run: |
          sudo rm -rf /usr/share/dotnet /usr/local/lib/android /opt/ghc /opt/hostedtoolcache/CodeQL
          docker system prune -af
      - uses: actions/checkout@v4
      - uses: docker/setup-buildx-action@v3
      - uses: docker/login-action@v3
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}
      - id: owner
        run: echo "name=${GITHUB_REPOSITORY_OWNER,,}" >> "$GITHUB_OUTPUT"
      - uses: docker/build-push-action@v6
        with:
          context: .
          file: docker/gpu.prod.Dockerfile
          push: true
          build-args: CLIPY_REVISION=${{ github.sha }}
          tags: |
            ghcr.io/${{ steps.owner.outputs.name }}/clipy-gpu:${{ github.sha }}
            ghcr.io/${{ steps.owner.outputs.name }}/clipy-gpu:latest
          labels: |
            org.opencontainers.image.revision=${{ github.sha }}
            org.opencontainers.image.source=${{ github.server_url }}/${{ github.repository }}
          # cache dans le registre : le cache GitHub (10 Go) est trop petit pour cette image
          cache-from: type=registry,ref=ghcr.io/${{ steps.owner.outputs.name }}/clipy-gpu:cache
          cache-to: type=registry,ref=ghcr.io/${{ steps.owner.outputs.name }}/clipy-gpu:cache,mode=max
```

- [ ] **Étape 9 : lancer les tests et construire l'image**

```bash
docker compose run --rm test pytest -q tests/test_deploy_files.py tests/test_deploy_scripts.py \
  tests/test_script_tests.py
./scripts/check-deploy.sh
docker run --rm -v "$PWD:/repo" -w /repo rhysd/actionlint:1.7.7 -color
docker build -f docker/gpu.prod.Dockerfile --build-arg CLIPY_REVISION=verification -t clipy-gpu:verification .
docker run --rm --gpus all --network clipping_default -e CF_S3_ENDPOINT=http://minio:9000 -e CF_S3_BUCKET=clipy-dev \
  clipy-gpu:verification python -m clipfactory.workers.runpod_handler --test_input '{"input": {"kind": "ping"}}'
```

Attendu : tests verts ; `check-deploy.sh` valide les trois fichiers ; actionlint sans erreur ; l'image se construit ;
le SDK RunPod exécute le handler localement (`--test_input`) et affiche `"cuda": true`, `"storage": true`,
`"revision": "verification"` (le nom du réseau Compose est donné par `docker network ls | grep default`).
`grep -rn "compose.tunnel\|gpu-prod" scripts deploy compose*.yaml .gitignore` ne renvoie rien.

- [ ] **Étape 10 : commit**

```bash
git add pyproject.toml docker/gpu.prod.Dockerfile compose.gpu.yaml .env.gpu.example .env.prod.example \
  compose.prod.yaml .gitignore scripts/deploy-remote.sh scripts/check-deploy.sh scripts/test.sh \
  .github/workflows/images.yml tests/test_deploy_files.py tests/test_deploy_scripts.py tests/test_script_tests.py
git commit -m "feat(deploiement): image clipy-gpu, worker du PC sans base et retrait du pont provisoire"
```

(`git rm` de l'étape 7 a déjà mis la suppression de `deploy/compose.tunnel.yaml` dans l'index.)

---
### Tâche 12 : bout en bout GPU en mode distant

**Fichiers :**
- Créer : `tests/e2e/test_pipeline_remote_gpu.py`

**Interfaces :**
- Consomme : `tests/e2e/test_pipeline_gpu.py` (`FIXTURE`, `MODELS`, `TranscriptAwareBrain`), `process_one`
  (étapes io), `process_remote` + `ApiClient` sur l'API de test (étapes GPU), `get_engine` piégé pendant le calcul.

- [ ] **Étape 1 : test** — `tests/e2e/test_pipeline_remote_gpu.py` :

```python
"""Bout en bout GPU en mode distant (spec D2 §7) : les étapes io tournent comme d'habitude ; les étapes GPU passent
par l'API des workers (en processus) et sont calculées sans base, comme sur le PC ou RunPod."""
import shutil
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clipfactory.api.app import app
from clipfactory.api.deps import get_session
from clipfactory.api.workers import get_sf
from clipfactory.config import sync_to_db
from clipfactory.db.models import GPU_KINDS, Clip, ClipState, Profile, TaskKind, UsageCost, Video, VideoState
from clipfactory.media import probe
from clipfactory.pipeline import metadata as metadata_mod
from clipfactory.pipeline import select as select_mod
from clipfactory.pipeline.registry import handlers_for
from clipfactory.queue import enqueue
from clipfactory.settings import get_settings
from clipfactory.storage import qa_key, render_key
from clipfactory.workers.remote import ApiClient, process_remote
from clipfactory.workers.run import process_one
from tests.e2e.test_pipeline_gpu import FIXTURE, MODELS, TranscriptAwareBrain

pytestmark = [pytest.mark.gpu, pytest.mark.skipif(not FIXTURE.exists(), reason="fixture locale absente")]
TOKEN = "e2e-distant-" + "x" * 32


@pytest.mark.timeout(1800)
def test_full_pipeline_with_a_remote_gpu_worker(sf, data_dir, store, monkeypatch, tmp_path):
    brain = TranscriptAwareBrain()
    monkeypatch.setattr(select_mod, "get_brain", lambda settings: brain)
    monkeypatch.setattr(metadata_mod, "get_brain", lambda settings: brain)
    if MODELS.is_dir():
        (data_dir / "models").symlink_to(MODELS)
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
        video_id = brain.video_id = video.id

    monkeypatch.setenv("CF_WORKER_TOKEN_LOCAL", TOKEN)
    get_settings.cache_clear()

    def override():
        with sf() as s:
            yield s

    app.dependency_overrides[get_session] = override
    app.dependency_overrides[get_sf] = lambda: sf
    from clipfactory.db import session as db_session

    def refuse():
        raise AssertionError("le worker GPU distant a voulu ouvrir la base")

    monkeypatch.setattr(db_session, "get_engine", refuse)
    api = ApiClient(TestClient(app, headers={"Authorization": f"Bearer {TOKEN}", "X-Worker-Name": "pc-e2e"}))
    io = handlers_for("io")
    t0 = time.monotonic()
    try:
        while process_one(sf, set(io), io, lease_s=600) or process_remote(api, beat_s=5):
            pass
    finally:
        app.dependency_overrides.clear()
    print(f"pipeline distant complet en {time.monotonic() - t0:.0f} s")

    with sf() as s:
        video = s.get(Video, video_id)
        assert video.state == VideoState.DONE, video.error
        clips = s.query(Clip).filter_by(video_id=video_id).all()
        assert any(c.state == ClipState.TO_REVIEW for c in clips), [c.qa_report for c in clips]
        for clip in clips:
            store.get_file(render_key(video_id, clip.id, "classic"), tmp_path / f"{clip.id}.mp4")
            assert (probe(tmp_path / f"{clip.id}.mp4").width, probe(tmp_path / f"{clip.id}.mp4").height) == \
                (1080, 1920)
            assert store.exists(qa_key(video_id, clip.id))
        gpu_rows = s.query(UsageCost).filter(UsageCost.kind.in_([k.value for k in GPU_KINDS])).all()
        assert gpu_rows and {r.worker for r in gpu_rows} == {"local"}
        assert video.language                                          # appliqué côté serveur
    assert list(get_settings().work_dir.iterdir()) == []
```

- [ ] **Étape 2 : lancer**

```bash
docker compose --profile tools run --rm test-gpu pytest -q -s -m gpu tests/e2e/test_pipeline_remote_gpu.py \
  tests/e2e/test_pipeline_gpu.py
```

Attendu : les deux bouts en bout passent (worker local en trois temps, worker distant sans base) ; la durée du
distant est du même ordre que celle du local.

- [ ] **Étape 3 : essai réel dans Compose** (worker distant en conteneur, base invalide)

```bash
docker compose restart api worker-io
docker compose stop worker-gpu
docker compose --profile distant up -d worker-gpu-distant
docker compose exec api clip add data/fixtures/fr_short.mp4
# attendre la fin : docker compose exec api clip status <id> (états des tâches), puis :
docker compose exec api clip gpu status            # « pc-dev  local  vu il y a … s »
docker compose logs --since 30m worker-gpu-distant | grep -c "tâche .*: done"
docker compose --profile distant stop worker-gpu-distant && docker compose start worker-gpu
```

Attendu : la vidéo arrive à `done` ; le worker distant n'a jamais ouvert la base (son adresse est invalide :
aucune erreur de connexion dans ses journaux, toutes les tâches GPU `done`). Si `data/fixtures/fr_short.mp4` est
absent, prendre n'importe quelle vidéo courte de `data/` (jamais une vidéo du compte réel).

- [ ] **Étape 4 : commit**

```bash
git add tests/e2e/test_pipeline_remote_gpu.py
git commit -m "test(gpu): bout en bout avec le worker GPU distant sans base"
```

---

### Tâche 13 : documentation et vérification complète

**Fichiers :**
- Créer : `docs/runpod.md`
- Modifier : `README.md`, `docs/deploiement.md`

- [ ] **Étape 1 : `docs/runpod.md`** — rédiger (en français) les sections suivantes, avec les commandes exactes de
ce plan et aucune valeur secrète :

1. **Vue d'ensemble** : schéma texte — `worker-io (répartiteur) → RunPod /run → machine L4 (runpod_handler →
   compute) → R2` et `PC (compose.gpu.yaml) → https://clipy.fr/backend/workers/* (Caddy) → api` ; le serveur
   prépare les entrées et applique les résultats ; aucune machine GPU ne voit la base. Trois temps des étapes
   (`steps.py`), `STEPS_VERSION`.
2. **Modes** : `runpod` (défaut en prod), `local`, `hybride` (PC présent = signe de vie < 60 s ; renfort au-delà
   de 3 tâches prêtes ; tâche d'un PC disparu reprise après son bail de 120 s) ; `clip gpu mode …`,
   `clip gpu status` ; un PC allumé tire aussi des tâches en mode `runpod`.
3. **L'image clipy-gpu** : construite par le workflow « Images » à chaque fusion sur `main`
   (`ghcr.io/eliesi/clipy-gpu:<sha>`) ; mêmes fichiers que le VPS ; **à chaque déploiement qui touche
   `clipfactory/`, mettre l'image du point d'accès RunPod sur le même SHA** (RunPod → Serverless → clipy-gpu →
   Manage → Edit endpoint → Container image → `ghcr.io/eliesi/clipy-gpu:<sha>` → Save : les machines se
   renouvellent) ; vérification : `clip runpod check --ping` affiche ce SHA. Une image d'un autre format refuse les
   tâches (message « mettre à jour l'image GPU »).
4. **Créer le point d'accès RunPod** (procédure de la tâche 14 détaillée) : accès au registre GHCR, volume réseau
   `clipy-models` (50 Go, centre de données avec des L4), point d'accès `clipy-gpu` (L4 24 Go, 0 machine active,
   3 au plus, inactivité 60 s, exécution 1800 s, FlashBoot, disque 40 Go, CUDA ≥ 12.8, volume monté sur
   `/runpod-volume`), tableau des variables : `CF_S3_ENDPOINT`, `CF_S3_REGION=auto`, `CF_S3_BUCKET=clipy-prod`,
   `CF_S3_ACCESS_KEY_ID={{ RUNPOD_SECRET_clipy_r2_key_id }}`, `CF_S3_SECRET_ACCESS_KEY={{
   RUNPOD_SECRET_clipy_r2_secret }}`, `CF_MODELS_DIR=/runpod-volume/models`, `HF_HOME=/runpod-volume/hf`,
   `CF_CACHE_MAX_GB=10`, `CF_MIN_FREE_GB=3` ; ne jamais y mettre `CF_ENV=prod` ni d'adresse de base.
5. **Le VPS** : variables de `.env.prod` (`CF_GPU_MODE`, `CF_RUNPOD_API_KEY`, `CF_RUNPOD_ENDPOINT_ID`,
   `CF_RUNPOD_MAX_INFLIGHT`, `CF_RUNPOD_EUR_PER_SECOND`, `CF_WORKER_TOKEN_LOCAL`) ; `docker compose exec api clip
   runpod check` puis `--ping --warm` (premier téléchargement des modèles sur le volume).
6. **Le PC** : `.env.gpu` depuis `.env.gpu.example`, `docker compose stop worker-gpu`, `docker compose -f
   compose.gpu.yaml up -d --build`, journaux, arrêt ; révoquer le PC : changer `CF_WORKER_TOKEN_LOCAL` sur le VPS
   puis `docker compose up -d api` (l'ancien jeton reçoit 401).
7. **Coûts** : `usage_cost.worker` et `billed_ms` ; `clip usage --runpod` (facture relue chaque heure, écart =
   chauffe, démarrages, tentatives réessayées) ; `clip bench` (copier la vidéo dans le conteneur `api` : `docker
   compose cp ref.mp4 api:/tmp/ref.mp4`, puis `docker compose exec api clip bench /tmp/ref.mp4 --mode runpod`) ;
   section « Mesures » à compléter par la tâche 15 (date, vidéo, temps, €/min de source, €/crédit, marges).
8. **Pannes** : RunPod injoignable (tâche remise en file sans tentative ; en `runpod`, alerte `runpod_down` après
   5 min ; bascule `clip gpu mode local`) ; travail RunPod en échec ou hors délai (reprises 1, 5, 25 min) ; PC
   éteint en cours de tâche ; tâche plus longue que 30 min (augmenter `CF_RUNPOD_EXECUTION_TIMEOUT_S` et le délai
   du point d'accès ensemble).
9. **Sécurité** : jetons distincts par machine (32 caractères au moins, comparés en temps constant), clé R2
   « workers » limitée au bucket, secrets RunPod dans RunPod, `.env.gpu` jamais commité ; la base n'est jamais
   exposée (le pont provisoire de D4 a été retiré ; `deploy-remote.sh` supprime `compose.tunnel.yaml` s'il reste).

- [ ] **Étape 2 : `docs/deploiement.md` et `README.md`**

- `docs/deploiement.md` : remplacer la section « Worker GPU provisoire (jusqu'à D2) » par une section « Calcul
  GPU » de trois lignes renvoyant à `docs/runpod.md` (RunPod par défaut, PC par `compose.gpu.yaml`, base jamais
  exposée) ; dans la vue d'ensemble, remplacer « worker GPU sur le PC (provisoire, D2) » par « calcul GPU : RunPod
  Serverless (répartiteur du worker-io) ou PC (API des workers) » ; ajouter `compose.gpu.yaml`,
  `.env.gpu.example`, `docker/gpu.prod.Dockerfile` à la liste des fichiers et `CF_RUNPOD_*`,
  `CF_WORKER_TOKEN_LOCAL` au tableau des secrets ; retirer toute mention de `compose.tunnel.yaml` et
  `.env.gpu-prod` (`grep -n "tunnel\|gpu-prod" docs/deploiement.md README.md` ne renvoie rien).
- `README.md` : section courte « Calcul GPU (RunPod, PC) » : modes, `clip gpu mode|status`, `clip runpod check`,
  `clip usage --runpod`, `clip bench`, service `worker-gpu-distant` (profil `distant`) pour essayer le mode
  distant en local, lien vers `docs/runpod.md`.

- [ ] **Étape 3 : vérification complète**

```bash
docker compose build api worker-io test
docker compose up -d
./scripts/test.sh --tout
docker compose --profile tools run --rm test-gpu pytest -q -m gpu
./scripts/check-deploy.sh --images
```

Attendu : « Tout est passé. », tests GPU verts (dont les deux bouts en bout), images construites. En cas d'échec,
corriger dans la tâche concernée (nouveau commit), puis relancer.

- [ ] **Étape 4 : commit**

```bash
git add docs/runpod.md docs/deploiement.md README.md
git commit -m "docs: calcul distant RunPod et PC"
```

---
# Partie B — actions avec l'utilisateur (RunPod, R2, VPS, PC)

Règles pour l'agent : il guide, propose les commandes exactes et vérifie les résultats affichés ; **l'utilisateur
saisit lui-même chaque secret** (dans RunPod, Cloudflare, GitHub, `/srv/clipy/.env.prod` sur le VPS et `.env.gpu`
sur le PC) ; l'agent ne lit, n'affiche ni ne copie jamais `.env.prod`, `.env.gpu` ni `.env.gpu-prod` ; aucun
`git push` ni fusion sans son accord explicite, demandé à chaque fois.

### Tâche 14 : préparer RunPod, la clé R2 « workers » et les jetons (avec l'utilisateur)

**Dépend de :** rien dans le dépôt (peut se faire pendant la partie A). **À finir avant :** T15.

- [ ] **Étape 1 : clé R2 « workers »** — Cloudflare → R2 → *Manage API tokens* → *Create API token* :
  nom `clipy-workers`, permission *Object Read & Write*, **limitée au bucket `clipy-prod`**, sans expiration (ou
  1 an, à noter). L'utilisateur garde l'identifiant et le secret pour les étapes 4 et 7 (ni dans le dépôt, ni dans
  la conversation).
- [ ] **Étape 2 : accès de RunPod à GHCR** — GitHub → *Settings → Developer settings → Personal access tokens
  (classic)* : jeton `runpod-ghcr`, portée `read:packages` seulement. RunPod → *Settings → Container Registry
  Auth* → *Add* : registre `ghcr.io`, utilisateur `EliesI`, ce jeton. (Variante, à décider par l'utilisateur :
  rendre le paquet `clipy-gpu` public — il ne contient aucun secret mais expose le code.)
- [ ] **Étape 3 : compte et clé RunPod** — crédit prépayé (10 € suffisent pour les essais) ; *Settings → API Keys*
  → clé `clipy-vps` (lecture/écriture ; restreinte au point d'accès si l'option existe, avec la lecture de la
  facturation). Elle n'ira que dans `/srv/clipy/.env.prod`.
- [ ] **Étape 4 : secrets RunPod** — *Secrets* → `clipy_r2_key_id` et `clipy_r2_secret` (valeurs de l'étape 1).
- [ ] **Étape 5 : volume réseau** — *Storage → Network Volumes → New* : `clipy-models`, 50 Go, dans un centre de
  données qui propose des L4 (vérifier la disponibilité affichée ; un centre européen si possible). Coût ≈ 3 €/mois.
- [ ] **Étape 6 : point d'accès** (après la première image `clipy-gpu`, voir T15 étape 1) — *Serverless → New
  Endpoint → Docker image* : image `ghcr.io/eliesi/clipy-gpu:<sha>`, identifiants du registre de l'étape 2, nom
  `clipy-gpu`, GPU **L4 (24 Go)** seulement, *Active workers* 0, *Max workers* 3, *Idle timeout* 60 s, *Execution
  timeout* 1800 s, *FlashBoot* activé, *Container disk* 40 Go, volume réseau `clipy-models` (monté sur
  `/runpod-volume`), *Allowed CUDA versions* 12.8 et plus, variables du tableau de `docs/runpod.md` (section 4).
  Noter l'identifiant du point d'accès.
- [ ] **Étape 7 : jeton du PC et fichiers de secrets** — l'utilisateur génère un jeton (`openssl rand -hex 32`),
  puis :
  - sur le VPS (`ssh clipy`, `nano /srv/clipy/.env.prod`), ajoute les lignes de la section « Calcul GPU » de
    `.env.prod.example` : `CF_GPU_MODE=runpod`, `CF_RUNPOD_API_KEY`, `CF_RUNPOD_ENDPOINT_ID`,
    `CF_RUNPOD_MAX_INFLIGHT=3`, `CF_RUNPOD_EUR_PER_SECOND=0.000165`, `CF_WORKER_TOKEN_LOCAL` (le jeton) ;
  - sur le PC, `cp .env.gpu.example .env.gpu` puis remplit `CF_WORKER_TOKEN` (le même jeton) et la clé R2
    « workers ».
  Vérification par l'agent, sans rien lire : `git status --short` ne montre ni `.env.gpu` ni aucun secret.

### Tâche 15 : mise en service et critères de réussite (avec l'utilisateur)

**Dépend de :** T13, T14.

- [ ] **Étape 1 : publication** — avec l'accord explicite de l'utilisateur à chaque fois : `git push -u origin
  feat/calcul-distant`, PR vers `develop` (`gh pr create --base develop`), CI verte, fusion ; puis, sur sa demande,
  `develop` → `main`. Attendre le workflow « Images » vert, trois images (`gh run watch`) ; noter le SHA.
- [ ] **Étape 2 : déploiement** — régler l'image du point d'accès RunPod sur ce SHA (T14 étape 6 si pas encore
  créé), puis `./scripts/deploy.sh <sha>`. Le script retire `compose.tunnel.yaml` s'il est encore sur le VPS
  (message « retrait du pont provisoire ») et recrée `db` sans port publié. Contrôles :
  `ssh clipy 'cd /srv/clipy && docker compose exec api clip gpu status'` → `mode GPU : runpod … RunPod configuré` ;
  `ssh clipy 'cd /srv/clipy && docker compose logs --since 5m worker-io | grep -i runpod'` → « répartiteur RunPod
  prêt ».
- [ ] **Étape 3 : machine RunPod** — `docker compose exec api clip runpod check` (joignable), puis `… clip runpod
  check --ping --warm` (premier démarrage : téléchargement de Whisper large-v3 et des modèles de détection sur le
  volume ; relancer jusqu'à voir `GPU : NVIDIA L4`, `stockage : ok`, les modèles listés et le bon SHA).
- [ ] **Étape 4 : critère 1 (RunPod seul)** — worker du PC arrêté ; l'utilisateur ajoute une vidéo courte (3 à
  5 min) sur le site avec un compte de test (pas le compte réel). Pendant le traitement, `clip gpu status` montre
  des tâches en vol sur RunPod ; à la fin, la vidéo est `done` avec des clips lisibles sur le site ;
  `clip usage <e-mail du compte de test>` montre un coût GPU non nul.
- [ ] **Étape 5 : critère 2a (PC seul)** — `clip gpu mode local` ; sur le PC : `docker compose stop worker-gpu`
  puis `docker compose -f compose.gpu.yaml up -d --build` ; `clip gpu status` → `pc-elies local vu il y a … s` ;
  nouvelle vidéo courte → `done`, lignes `usage_cost` des étapes GPU avec `worker = local`.
- [ ] **Étape 6 : critère 2b (hybride, PC éteint en cours de route)** — `clip gpu mode hybride` ; vidéo de
  10 min environ ; pendant les rendus, sur le PC : `docker compose -f compose.gpu.yaml stop`. Dans les 2 minutes,
  `clip gpu status` montre RunPod en renfort ; la vidéo finit `done`. Remettre le mode voulu par l'utilisateur
  (`clip gpu mode runpod` par défaut).
- [ ] **Étape 7 : critère 3 (aucune base exposée)** — `ssh clipy 'ls /srv/clipy'` sans `compose.tunnel.yaml` ;
  `ssh clipy 'cd /srv/clipy && docker compose port db 5432'` ne renvoie aucune adresse ; l'utilisateur supprime
  `.env.gpu-prod` de son PC. Décision à lui proposer : changer le mot de passe de la base, qui est passé par le PC
  (`ALTER USER clip PASSWORD …` dans `db`, puis `POSTGRES_PASSWORD` et `CF_DATABASE_URL` de `.env.prod`, puis
  `./scripts/deploy.sh <sha>`).
- [ ] **Étape 8 : critère 5 (banc d'essai)** — vidéo de référence d'une heure (choisie par l'utilisateur) :
  `scp ref.mp4 clipy:/tmp/ref.mp4`, puis `ssh clipy 'cd /srv/clipy && docker compose cp /tmp/ref.mp4
  api:/tmp/ref.mp4 && docker compose exec api clip bench /tmp/ref.mp4 --mode runpod'`. Relever temps total, temps
  par étape, €/min de source, €/crédit et marges ; si l'utilisateur le souhaite, refaire avec `--mode local` (PC)
  pour comparer. Reporter les chiffres dans la section « Mesures » de `docs/runpod.md` (commit
  `docs(runpod): mesures du banc d'essai`, push seulement avec accord).
- [ ] **Étape 9 : critère 4 (rapprochement)** — le lendemain : `docker compose exec api clip usage --runpod`
  → ligne du jour de l'essai avec le facturé RunPod, la somme des tâches et l'écart (attendu : écart positif, temps
  de chauffe et démarrages). Si la facture n'apparaît pas, consulter `docker compose logs worker-io | grep
  "facture RunPod"` (droits de la clé RunPod sur la facturation).
- [ ] **Étape 10 : bilan** — résumer à l'utilisateur les résultats des cinq critères et les écarts éventuels
  (prix réel par crédit comparé à l'estimation de 0,012 €/crédit du modèle économique).

---

## Couverture de la spec

| Spec | Tâches |
| --- | --- |
| §1 critère 1 (RunPod seul) | 8, 11, 15 (étape 4) |
| §1 critère 2 (PC seul, hybride avec bascule) | 6, 7, 8, 12, 15 (étapes 5–6) |
| §1 critère 3 (aucune base côté worker, pont retiré) | 2–4, 7, 11, 12, 15 (étape 7) |
| §1 critère 4 (`worker`, coût réel, écart avec la facture) | 1, 5, 9, 15 (étape 9) |
| §1 critère 5 (`clip bench`) | 10, 15 (étape 8) |
| §2 API des workers, idempotence, bail, fichiers par le stockage | 5, 6 |
| §2 séparation calcul / application | 2, 3, 4 |
| §3 répartiteur, modes, plafond, `clip gpu mode/status`, pannes et alerte | 5, 8, 9 |
| §4 image `clipy-gpu`, GHCR, point d'accès, `clip runpod check`, PC | 7, 9, 11, 13, 14 |
| §5 coûts, rapprochement quotidien, banc d'essai | 1, 9, 10 |
| §6 sécurité (jetons, Caddy, clé R2 « workers », base fermée) | 1, 6, 11, 13, 14 |
| §7 tests (faux RunPod, API de test, RustFS, GPU) | 2–12 |
