# Agent Clipy : côté PC

L'agent (compte Clipy, passe tous les 2 jours) découvre les rediffusions, choisit les moments et programme les
publications. La passe tourne sur le VPS ; le PC fournit le worker GPU et Claude Code (abonnement Claude du PC).

## Fonctionnement

`scripts/agent-nuit.sh` : démarre le worker (`compose.gpu.yaml`, image `clipy-gpu-agent:local` = image gpu.prod locale
+ Claude Code, sans reconstruction), attend (5 min au plus, `AGENT_ATTENTE`) que `clip gpu status` affiche
`PC agent : actif` en production (le PC réservé à l'agent n'est pas compté comme `PC : actif`), puis lance
`python -m clipfactory.agent lancer` sur le VPS par SSH. Réglages : `CLIPY_SSH` (défaut `clipy@76.13.4.171`),
`CLIPY_DIR` (défaut `/srv/clipy`).

Prérequis : Docker dans WSL, `.env.gpu` rempli, `~/.claude` et `~/.claude.json` connectés (`claude` lancé une fois sur
le PC), clé SSH vers le VPS sans mot de passe. Le conteneur monte ces deux chemins en lecture-écriture.

## Après chaque déploiement en production

Le script ne reconstruit pas l'image (pas de construction la nuit depuis une branche quelconque). Après chaque
déploiement, la reconstruire à la main depuis un `main` à jour, pour que le worker du PC parle la même version que la
production :

```bash
git switch main && git pull && docker compose -f compose.gpu.yaml build worker-gpu
```

## Planificateur de tâches Windows

1. Nouvelle tâche, déclencheur : tous les 2 jours à 01:00.
2. Conditions : cocher « Réveiller l'ordinateur pour exécuter cette tâche ». Mise en veille désactivée la nuit.
3. Action : programme `wsl.exe`, arguments
   `-d <distribution> -- /home/elies/projets/clipping/scripts/agent-nuit.sh`.

## Commandes utiles

- Passe à la main : `./scripts/agent-nuit.sh` ; sans rien publier : `./scripts/agent-nuit.sh --sans-publier`.
- État de l'agent : `ssh clipy@76.13.4.171 "cd /srv/clipy && docker compose -f compose.prod.yaml exec -T api python -m clipfactory.agent etat"`.
- Vérifier Claude dans l'image : `docker compose -f compose.gpu.yaml run --rm worker-gpu claude -p "réponds ok" --output-format json`.

## Arrêter l'agent

Désactiver la tâche planifiée, puis `docker compose -f compose.gpu.yaml down` pour arrêter le worker du PC. Sans
worker agent, les tâches de l'agent attendent ; le worker de production normal n'est pas touché.
