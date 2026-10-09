# Calcul GPU : RunPod Serverless et PC

Guide d'exploitation du calcul distant. Aucune valeur secrète ici : chaque secret est saisi par son propriétaire dans
RunPod, Cloudflare, `/srv/clipy/.env.prod` (VPS) ou `.env.gpu` (PC).

## 1. Vue d'ensemble

```
worker-io (répartiteur, VPS) → RunPod /run → machine L4 (runpod_handler → compute) → R2
PC (compose.gpu.yaml) → https://www.clipy.fr/backend/workers/* (Caddy) → api → base
```

Chaque étape GPU (`clipfactory/pipeline/steps.py`) se fait en trois temps : le serveur prépare les entrées
(`build_inputs`), la machine GPU calcule sans base (`compute`, fichiers par R2), le serveur applique le résultat
(`apply_result`). Aucune machine GPU ne voit la base. `STEPS_VERSION` (dans `steps.py`) est le format de ces échanges :
une image d'une autre version refuse les tâches (message « mettre à jour l'image GPU »).

## 2. Modes

- `runpod` (défaut en production) : le répartiteur du worker-io envoie les tâches à RunPod.
- `local` : seul le PC calcule.
- `hybride` : le PC est présent s'il a donné signe de vie il y a moins de 60 s ; RunPod renforce au-delà de 3 tâches
  prêtes ; la tâche d'un PC disparu est reprise après son bail de 120 s.

Commandes (dans le conteneur `api`, sur le VPS) : `docker compose exec api clip gpu mode [runpod|local|hybride]`
(sans argument : affiche) et `docker compose exec api clip gpu status`. Un PC allumé tire aussi des tâches en mode
`runpod`.

**YouTube reste sur le PC.** YouTube bloque les adresses de centre de données : le téléchargement d'un lien YouTube
(`INGEST_REMOTE`) et sa pré-analyse (tâche `pc_only`) ne sont tirés que par le PC, jamais envoyés à RunPod. En mode
`runpod` seul, ces liens attendent tant que le PC est éteint. Les rediffs Twitch et les fichiers envoyés passent par
RunPod.

## 3. L'image clipy-gpu

Le workflow « Images » la construit à chaque fusion sur `main` : `ghcr.io/eliesi/clipy-gpu:<sha>` (et `latest`),
avec les mêmes fichiers que le VPS (`docker/gpu.prod.Dockerfile`). Un push sur `develop` construit aussi
`ghcr.io/eliesi/clipy-gpu:<sha>` (et `staging`) : l'image de test du staging.

**Staging** (local pour l'instant) : point d'accès `clipy-gpu-dev` (`dl2gjykuvgwsit`, 1 machine au plus), mêmes
variables que `clipy-gpu` sauf `CF_S3_BUCKET=clipy-staging` et la clé R2 staging (secrets `clipy_staging_r2_key_id`,
`clipy_staging_r2_secret`). Images de staging à la demande (`gh workflow run Images --ref develop`), puis New
Release de `clipy-gpu-dev` sur le sha. Le local s'y
branche par `CF_EXTRA_ENV_FILE=.env.staging docker compose up -d api worker-io` puis `clip gpu mode runpod`.

**À chaque déploiement qui touche `clipfactory/` ou `prompts/`, mettre l'image du point d'accès sur le même SHA** :
RunPod, Serverless, `clipy-gpu`, Manage, Edit endpoint, Container image, `ghcr.io/eliesi/clipy-gpu:<sha>`, Save (les
machines se renouvellent). Vérification : `docker compose exec api clip runpod check --ping` affiche ce SHA. Le PC se
met à jour par `docker compose -f compose.gpu.yaml up -d --build`.

## 4. Préparer le point d'accès RunPod

1. Accès au registre : RunPod, Settings, Container Registry Auth : GHCR, utilisateur `EliesI`, jeton GitHub
   `read:packages`.
2. Clé R2 « workers » : Cloudflare R2, jeton « Object Read & Write » limité au bucket `clipy-prod`, distinct de la
   clé de l'API.
3. Secrets RunPod (Settings, Secrets) : `clipy_r2_key_id` et `clipy_r2_secret` (clé « workers »), plus un secret par
   clé du cerveau et des services (voir le tableau).
4. Volume réseau `clipy-models` : 50 Go, dans un centre de données qui propose des L4.
5. Point d'accès `clipy-gpu` : image `ghcr.io/eliesi/clipy-gpu:<sha>`, GPU L4 24 Go, 0 machine active, 3 machines au
   plus, inactivité 60 s, délai d'exécution **7200 s** (la pré-analyse d'une longue rediff dépasse 30 min ; les
   autres tâches sont plafonnées à `CF_RUNPOD_EXECUTION_TIMEOUT_S`, 1800 s par défaut, côté VPS), FlashBoot, disque
   40 Go, CUDA 12.8 au moins, volume monté sur `/runpod-volume`.

Variables d'environnement du point d'accès (les secrets du worker, sans aucune adresse de base) :

| Variable | Valeur |
|---|---|
| `CF_S3_ENDPOINT` | adresse du compte R2 |
| `CF_S3_REGION` | `auto` |
| `CF_S3_BUCKET` | `clipy-prod` |
| `CF_S3_ACCESS_KEY_ID` | `{{ RUNPOD_SECRET_clipy_r2_key_id }}` |
| `CF_S3_SECRET_ACCESS_KEY` | `{{ RUNPOD_SECRET_clipy_r2_secret }}` |
| `CF_ELEVENLABS_KEY` | secret RunPod (Scribe ; vide : Whisper) |
| `CF_TWITCH_CLIENT_ID`, `CF_TWITCH_CLIENT_SECRET` | secrets RunPod (clips des spectateurs ; vides : signalé, sans blocage) |
| `CF_BRAIN_BACKEND` | `anthropic_api` (`claude_code` est absent de l'image) |
| `ANTHROPIC_API_KEY` | secret RunPod |
| `CF_BRAIN_MODEL` | le même modèle que `.env.prod` |
| `CF_MODELS_DIR` | `/runpod-volume/models` |
| `HF_HOME` | `/runpod-volume/hf` |
| `CF_CACHE_MAX_GB` | `10` |
| `CF_MIN_FREE_GB` | `3` |
| `CF_WHISPER_MODEL` | facultatif (défaut `large-v3`) |

Ne jamais y mettre `CF_ENV=prod`, `CF_DATABASE_URL` ni aucune adresse de base : le worker n'en a pas besoin et ne doit
pas pouvoir la joindre.

## 5. Le VPS

Variables de `/srv/clipy/.env.prod` : `CF_GPU_MODE`, `CF_RUNPOD_API_KEY`, `CF_RUNPOD_ENDPOINT_ID`,
`CF_RUNPOD_MAX_INFLIGHT`, `CF_RUNPOD_EUR_PER_SECOND`, `CF_WORKER_TOKEN_LOCAL` (et `CF_WORKER_TOKEN_RUNPOD`,
facultatif). Après un déploiement :

```bash
docker compose exec api clip runpod check
docker compose exec api clip runpod check --ping --warm   # premier téléchargement des modèles sur le volume
```

## 6. Le PC

1. `.env.gpu` depuis `.env.gpu.example` (jamais commité) : `CF_API_URL=https://www.clipy.fr/backend`,
   `CF_WORKER_TOKEN` (= `CF_WORKER_TOKEN_LOCAL` du VPS), clé R2 « workers », clés du cerveau et des services.
2. `docker compose stop worker-gpu` (le worker de développement travaille pour la base locale).
3. `docker compose -f compose.gpu.yaml up -d --build`.
4. Journaux : `docker compose -f compose.gpu.yaml logs -f worker-gpu` ; arrêt : `docker compose -f compose.gpu.yaml down`.

Révoquer le PC : changer `CF_WORKER_TOKEN_LOCAL` sur le VPS puis `docker compose up -d api` ; l'ancien jeton reçoit
401. La bascule depuis l'ancien worker provisoire est décrite dans `docs/deploiement.md` (section 11).

## 7. Coûts

Chaque tâche enregistre son worker (`usage_cost.worker`) et le temps facturé (`billed_ms`). `clip usage --runpod` compare
la facture RunPod (relue chaque heure) à la somme des tâches : l'écart vient de la chauffe, des démarrages et des
tentatives réessayées. `clip bench` mesure un parcours complet :

```bash
docker compose cp ref.mp4 api:/tmp/ref.mp4
docker compose exec api clip bench /tmp/ref.mp4 --mode runpod
```

### Mesures

À compléter par la tâche 15 : date, vidéo, temps, euros par minute de source, euros par crédit, marges.

## 8. Pannes

- RunPod injoignable : la tâche est remise en file sans compter de tentative ; en mode `runpod`, alerte `runpod_down`
  après 5 min ; bascule possible par `clip gpu mode local`.
- Travail RunPod en échec ou hors délai : reprises à 1, 5 et 25 min.
- PC éteint en cours de tâche : le bail expire (120 s) et la tâche est reprise (par RunPod, sauf tâche YouTube
  réservée au PC, qui attend son retour).
- Tâche de plus de 30 min : augmenter ensemble `CF_RUNPOD_EXECUTION_TIMEOUT_S` (VPS) et le délai d'exécution du point
  d'accès.

## 9. Sécurité

Jetons distincts par machine (32 caractères au moins, comparés en temps constant) ; clé R2 « workers » limitée au
bucket ; secrets RunPod gardés dans RunPod ; `.env.gpu` jamais commité ; la base n'est jamais exposée (le pont
provisoire a été retiré : `deploy-remote.sh` supprime `compose.tunnel.yaml` s'il en reste un sur le VPS).

**Release GPU de la prod** : faite par `scripts/deploy.sh` (étape « release GPU », `python -m clipfactory.gpu_release`) :
le template de `clipy-gpu` passe sur `clipy-gpu:<sha>` du même commit que le VPS, par l'API REST de RunPod. Les
machines en cours finissent leur tâche sur l'ancienne image : attendre quelques minutes (ou vérifier l'image du
worker qui prend le job) avant de juger un test. En cas d'échec, le script le signale et la New Release se fait
dans la console.

