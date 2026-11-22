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

## Rediffs réservées aux abonnés

Sans cookies, l'agent saute les rediffs Twitch réservées aux abonnés (« You must be logged into an account that has
access to this subscriber-only content »). Avec les cookies d'un compte Twitch abonné au streamer, il les lit — pour
ses propres vidéos seulement, jamais pour celles des clients :

1. se connecter à Twitch avec le compte abonné (navigation privée), exporter les cookies (extension « Get cookies.txt
   LOCALLY ») et ne garder que les lignes `twitch.tv` (en-tête Netscape compris) dans `secrets/twitch-cookies.txt` ;
2. lancer `./scripts/twitch-cookies.sh` depuis le PC : il pose `CF_TWITCH_COOKIES_B64` dans `.env.prod` du VPS
   (api et worker-io relancés) et dans `.env.gpu` ;
3. relancer le worker du PC : `docker compose -f compose.gpu.yaml up -d worker-gpu` (aucun rendu en cours).

Les cookies expirent (déconnexion, changement de mot de passe, fin d'abonnement) : les rediffs redeviennent illisibles,
il suffit de les réexporter et de relancer le script.

## Chaînes YouTube de rediffusions

Les rediffs Twitch de Domingo et JLTomy sont réservées aux abonnés : l'agent lit à la place leurs chaînes de
rediffusions YouTube (`youtube:` dans `config/agent.yaml`, onglet « Vidéos »). Il prend les 15 dernières vidéos
(liste à plat), ne garde que les titres de GTA (« GTA », « GTA 6 », « GTA VI », « Grand Theft Auto »), écarte les
directs en cours ou à venir, puis lit chaque candidate pour sa date (même fenêtre, même limite par streamer que
Twitch). Plage : le chapitre de GTA s'il y en a un, sinon toute la vidéo. Profil `twitch` (webcam + jeu). Les
cookies YouTube de la production servent aussi à lire la chaîne depuis le VPS.

## Commandes utiles

- Passe à la main : `./scripts/agent-nuit.sh` ; sans rien publier : `./scripts/agent-nuit.sh --sans-publier`.
- État de l'agent : `ssh clipy@76.13.4.171 "cd /srv/clipy && docker compose -f compose.prod.yaml exec -T api python -m clipfactory.agent etat"`.
- Vérifier Claude dans l'image : `docker compose -f compose.gpu.yaml run --rm worker-gpu claude -p "réponds ok" --output-format json`.

## Arrêter l'agent

Désactiver la tâche planifiée, puis `docker compose -f compose.gpu.yaml down` pour arrêter le worker du PC. Sans
worker agent, les tâches de l'agent attendent ; le worker de production normal n'est pas touché.
