# D2 — Calcul distant (RunPod Serverless + PC de l'utilisateur) — conception

Date : 2026-10-03 · Branche : `feat/calcul-distant` (tirée de la dernière branche du socle, D4)

## 1. Intention

Faire tourner les étapes GPU (transcription, ajustement, analyse, rendu, contrôle qualité) hors du VPS : sur **RunPod
Serverless (L4)**, payé à la seconde et à 0 € sans travail, et/ou sur le **PC de l'utilisateur**, sans qu'aucun des deux
n'accède à la base. Mesurer le **coût réel** par tâche et par crédit.

Décisions de l'utilisateur :
- le serveur envoie chaque tâche GPU à RunPod ; le PC tire ses tâches par l'API en HTTPS avec un jeton de worker ;
- une tâche RunPod par tâche du pipeline (pas de lots), machine gardée chaude ~60 s, modèles sur un volume réseau ;
- interrupteur `CF_GPU_MODE` = `runpod` (défaut en prod) | `local` | `hybride` (PC d'abord, RunPod en renfort/secours) ;
- clé R2 « workers » distincte de celle de l'API ; secrets RunPod réglés dans RunPod ;
- coût réel enregistré par tâche (temps facturé RunPod) + rapprochement quotidien avec la facturation RunPod ;
- banc d'essai `clip bench` avant l'ouverture.

Critères de réussite :
1. Une vidéo ajoutée sur le site est traitée de bout en bout avec `CF_GPU_MODE=runpod`, sans worker GPU local.
2. Même chose avec `CF_GPU_MODE=local` (PC seul) et `hybride` (PC éteint en cours de route → RunPod prend le relais).
3. Aucun worker GPU n'a d'accès à la base ; le pont provisoire de D4 (`.env.gpu-prod` avec le mot de passe de la
   base) est supprimé.
4. `usage_cost` porte `worker = runpod | local` et le coût réel ; `clip usage` montre l'écart avec la facture RunPod.
5. `clip bench` donne temps, coût par minute de source et coût par crédit sur une vidéo de référence d'une heure.

Hors périmètre : choix automatique du GPU le moins cher, plusieurs fournisseurs, lots de tâches.

## 2. API des workers (`clipfactory/api/workers.py`)

Jeton de worker (`CF_WORKER_TOKEN`, comparé en temps constant ; un jeton par type : `local`, `runpod`) :
- `POST /workers/claim {kinds}` → la prochaine tâche GPU (même règle que `claim()` : bail, tentatives) avec tout ce
  dont l'étape a besoin sans base : données de la tâche, de la vidéo, du clip, du plan, du montage, du modèle de style,
  des réglages de cadrage ; ou 204.
- `POST /workers/heartbeat {task_id, attempts}` → renouvelle le bail (409 si perdu).
- `POST /workers/complete {task_id, attempts, result}` → applique le résultat (colonnes que l'étape écrivait en base :
  langue, bornes, plan_path, cam_box, rendu, rapport qualité…) puis enchaîne (`next_tasks`), dans une transaction ;
  idempotent (même tentative déjà terminée → 200 sans effet).
- `POST /workers/fail {task_id, attempts, error, permanent}`.
- Les fichiers passent toujours par le stockage (clé R2 « workers »), jamais par l'API.

Refonte des étapes GPU : chaque handler est séparé en **calcul** (`compute(inputs, workspace) -> result`, sans
session SQLAlchemy) et **application** (`apply(s, task, result)`, côté serveur). Le worker local actuel et les tests
appellent les deux à la suite ; le worker distant appelle `compute` et renvoie `result`.

## 3. Répartition (`clipfactory/gpu_dispatch.py`, dans le worker-io du VPS)

- `CF_GPU_MODE=runpod` : chaque tâche GPU en attente est réservée par le répartiteur puis envoyée à RunPod
  (`POST /run` du point d'accès, charge utile = celle de `/workers/claim`) ; le répartiteur suit le statut
  (`/status`), renouvelle le bail tant que le travail tourne, puis appelle la même logique que `complete`/`fail`.
  Au plus `CF_RUNPOD_MAX_INFLIGHT` (3) tâches en vol.
- `CF_GPU_MODE=local` : le répartiteur ne fait rien ; le PC tire les tâches.
- `CF_GPU_MODE=hybride` : le répartiteur n'envoie à RunPod que si aucun worker local n'a donné signe de vie depuis
  60 s, ou si plus de 3 tâches GPU attendent.
- `clip gpu mode <runpod|local|hybride>` (stocké en base, lu à chaque tour ; `CF_GPU_MODE` = valeur initiale) ;
  `clip gpu status` (workers vus, tâches en vol, mode).
- Pannes : expiration ou erreur RunPod → `fail` (reprises 1, 5, 25 min) ; RunPod injoignable : en `hybride`, attente
  du PC ; en `runpod`, alerte e-mail à l'administrateur (alertes de D4).

## 4. Images et RunPod

- Image `clipy-gpu` (dérivée de `docker/gpu.Dockerfile`) avec un point d'entrée RunPod (`runpod` SDK, handler qui
  appelle `compute`) ; publiée sur GHCR par la CI.
- Point d'accès Serverless : GPU L4, volume réseau monté pour les modèles (`CF_MODELS_DIR`), 0 à 3 machines, délai
  d'inactivité 60 s, délai d'exécution maximal 30 min ; variables : clé R2 « workers », bucket, point d'accès R2.
  Procédure documentée (`docs/runpod.md`) et commande `clip runpod check` (appel de santé du point d'accès).
- PC : service `worker-gpu` en mode distant (`CF_WORKER_REMOTE=1`, `CF_API_URL=https://clipy.fr/backend`,
  `CF_WORKER_TOKEN`, clé R2 « workers ») dans `.env.gpu` (jamais commité).

## 5. Coûts

- `usage_cost.worker` = `runpod` | `local` ; pour RunPod, coût = `executionTime` renvoyé × `CF_RUNPOD_EUR_PER_SECOND`
  (L4) ; pour le PC, coût électrique nul par défaut (réglable).
- Rapprochement quotidien : lecture de la facturation RunPod (API) → table `runpod_billing_day` ; `clip usage` affiche
  le total facturé du jour/mois et l'écart avec la somme des tâches (temps de chauffe, démarrages).
- `clip bench <fichier> [--mode runpod|local]` : traite la vidéo sur un compte technique sans limite, attend la fin,
  affiche temps par étape, coût total, coût par minute de source et coût par crédit, et le compare au prix de vente.

## 6. Sécurité

- Jetons de worker longs, distincts par type, révocables (changement de réglage) ; routes `/workers/*` refusées sans
  jeton et non exposées par Caddy hors de `/backend/workers/*`.
- Clé R2 « workers » limitée au bucket ; aucune donnée personnelle dans les charges utiles hormis ce que l'étape exige
  (transcription, titres).
- La base n'est jamais exposée ; le pont de D4 est retiré du code et de la doc.

## 7. Tests

- Séparation calcul/application : chaque étape GPU produit le même résultat en base qu'avant (tests existants verts).
- API des workers : jeton requis, claim/heartbeat/complete/fail, bail perdu (409), idempotence de `complete`.
- Répartiteur : modes `runpod`/`local`/`hybride` avec un faux RunPod (aucun réseau), reprises, plafond en vol,
  bascule quand le PC disparaît.
- Worker distant : cycle complet contre l'API de test (worker en processus, stockage RustFS).
- Coûts : lignes `usage_cost` avec `worker`, rapprochement avec une facture simulée.
- Bout en bout GPU (local) en mode distant.
- Manuel avec l'utilisateur : point d'accès RunPod réel, vidéo de référence, `clip bench`, bascule hybride.
