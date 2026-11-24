# Agent Clipy : côté PC

L'agent (compte Clipy, passe tous les 2 jours) découvre les rediffusions de GTA et en monte le plus de clips
possible. Il ne publie rien : l'utilisateur trie les clips et les programme lui-même depuis le calendrier du site. La
passe tourne sur le VPS ; le PC fournit le worker GPU et Claude Code (abonnement Claude du PC).

## Déroulé d'une passe

- **Découverte** (lancement) : nouvelles rediffusions des `max_vod_age_days` (7) derniers jours
  (`vods_per_streamer` par chaîne), ajoutées aux rediffusions suivies (table `agent_vod` : passage du jeu, curseur,
  finie ou non). Déjà suivie, ou entièrement analysée par une passe d'avant les tranches qui en a tiré des passages :
  ignorée. Les autres rediffusions des anciennes passes (closes à l'échéance, jamais analysées) sont reprises par
  tranches depuis le début.
- **Tranches** : chaque rediffusion est analysée par tranches de `chunk_minutes` (60 min) qui se chevauchent de
  `chunk_overlap_minutes` (3 min), dans le passage du jeu seulement. Une tranche = une vidéo de l'agent (recherche des
  moments sur le PC). Au plus `parallel_chunks` (2) tranches en attente ou en cours, une par rediffusion ; dès qu'une
  finit, la suivante part : tour à tour par streamer, la rediffusion la plus récente d'abord.
- **Téléchargement** : seuls l'audio et le chat de la tranche sont lus (pas toute la rediffusion) ; le dossier de
  recherche `moments/<vidéo>` du cache est supprimé à la fin de la recherche.
- **Choix** : tous les moments proposés dans la tranche sont montés, sans seuil de score, sans doublon (chevauchement
  de plus de 50 % avec un moment déjà choisi, dans la tranche ou la tranche voisine). Une tranche ne garde que les
  moments dont le milieu est à plus d'un demi-chevauchement de ses coupes (sauf début et fin de la rediffusion) :
  chaque moment revient à la tranche où il n'est pas tronqué.
- **Curseur** : il n'avance que quand la recherche des moments d'une tranche est finie ; la passe suivante reprend
  là. Une tranche en échec est refaite, et sautée après 3 échecs de suite ; rediffusion inaccessible (supprimée,
  expirée, réservée aux abonnés) ou publiée depuis plus de `max_vod_age_days` (7) jours : abandonnée. Rediffusion
  finie quand le curseur atteint la fin du passage du jeu. Crédits insuffisants : une alerte, les tranches attendent
  (ni échec ni nouvelle recherche) et reprennent au tour suivant.
- **Fin de la passe** : aucune échéance par défaut. La passe tourne jusqu'à ce que l'utilisateur l'arrête
  (`./scripts/agent-nuit.sh --arreter`, ou `python -m clipfactory.agent arreter` sur le VPS ; alias `stop`), ou
  d'elle-même quand il ne reste rien à analyser ni à monter. L'arrêt est immédiat et sans effet s'il n'y a pas de
  passe : les tranches déjà finies sont encore choisies, les tâches ouvertes closes, la tranche en cours relâchée
  (minutes rendues, curseur pas avancé : refaite à la passe suivante), puis le récapitulatif part.
- **Échéance automatique (option)** : `deadline: "11:00"` dans `config/agent.yaml` → le prochain 11:00 (Paris) au
  moins `min_pass_hours` (8 h) après le lancement (lancée à 01:00 : le jour même ; à 09:14 : le lendemain, le PC doit
  alors rester allumé jusque-là), puis même fin que l'arrêt.
- **Sans terminal** : `lancer` rend la main aussitôt ; la passe vit dans la boucle du worker-io du VPS (un tour
  toutes les 5 min) et le worker du PC est un conteneur qui redémarre seul. Fermer le terminal ou la session SSH
  n'arrête rien. L'alerte « aucune passe depuis 50 h » ne part pas tant qu'une passe est en cours.
- **Telegram** : une ligne par tranche finie (« ✂️ streamer — titre [hh:mm→hh:mm] : N moments, N clips lancés »),
  puis le récapitulatif (par streamer : tranches, heures analysées, clips prêts, écartés faute de webcam, rediffusions
  finies et restantes ; lien vers les clips).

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

- Passe à la main : `./scripts/agent-nuit.sh` ; l'arrêter : `./scripts/agent-nuit.sh --arreter`.
- État de l'agent (passe et rediffusions suivies) : `ssh clipy@76.13.4.171 "cd /srv/clipy && docker compose -f compose.prod.yaml exec -T api python -m clipfactory.agent etat"`.
- Vérifier Claude dans l'image : `docker compose -f compose.gpu.yaml run --rm worker-gpu claude -p "réponds ok" --output-format json`.

## Arrêter l'agent

Arrêter la passe en cours (`./scripts/agent-nuit.sh --arreter`), désactiver la tâche planifiée, puis `docker compose -f compose.gpu.yaml down` pour arrêter le worker du PC. Sans
worker agent, les tâches de l'agent attendent ; le worker de production normal n'est pas touché.
