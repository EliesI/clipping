# Agent du compte TikTok Clipy.fr : clips GTA 6 automatiques

Date : 2026-11-20. Statut : conception, réponses de l'utilisateur intégrées le 2026-11-20, à valider.

## Intention

Faire vivre le compte TikTok **Clipy.fr** (compte vitrine de Clipy) sans intervention : **4 clips publiés par jour**,
tirés des lives **GTA 6** de quatre streamers. GTA 6 vient de sortir, tout le monde le streame et le cherche : c'est le
moment de montrer ce que fait Clipy (cadrage gaming, sous-titres, montage) à des clippeurs, et de les amener sur le site.

Chaque clip doit être un vrai moment **trouvé par Clipy** : c'est la preuve du produit, pas un repost.

## Objectifs

- Une **passe de nuit tous les deux jours** sur le PC de l'utilisateur (RTX 5070, 12 Go) : récupérer les rediffusions
  GTA 6 récentes, les analyser avec le pipeline Clipy, monter les clips, les programmer.
- **8 clips programmés par passe** (2 jours × 4), aux heures fixes 12 h, 17 h, 19 h, 21 h (heure de Paris), en
  publication directe publique.
- Un **récapitulatif Telegram** à la fin de chaque passe (clips retenus, heures, liens) et une alerte en cas d'échec.
- L'utilisateur peut annuler ou reprogrammer un clip depuis le site (fonctions existantes), rien ne l'oblige à valider.

## Non-objectifs

- Pas une fonctionnalité pour les utilisateurs de Clipy (pas de « pilote automatique » client) : un outil interne pour
  un seul compte.
- Pas d'autres jeux ni d'autres plateformes (Shorts, Reels) pour l'instant.
- Pas de validation humaine obligatoire avant publication.

## Anti-objectifs (échec même si « ça marche »)

- Faire signaler ou bannir le compte : spam aux yeux de TikTok (`spam_risk_*`), contenu réutilisé sans valeur ajoutée.
- Bloquer les déploiements de la prod : des tâches qui restent ouvertes parce que le PC est éteint (règle : aucune
  tâche `state <> 'done'` avant un déploiement).
- Dépenser de l'argent : pas de RunPod ; l'API Anthropic seulement pour les deux étapes qui tournent en prod (voir
  Contraintes), budget de l'ordre de 5 à 10 € par mois, à mesurer sur la première passe.
- Polluer les statistiques et la facturation de la prod (compte exclu des stats, pas de crédits réels consommés).

## Contraintes

- **Calcul sur le PC autorisé** pour cet agent uniquement (exception à la règle « aucun calcul sur le PC »).
- **IA : l'abonnement Claude Max de l'utilisateur** (`brain_backend = claude_code`) pour la recherche des moments, qui
  tourne sur le worker du PC (pré-analyse) et représente l'essentiel du travail de l'IA.
- **API Anthropic acceptée** (décision de l'utilisateur, option « 1a ») pour les deux étapes qui tournent en prod et
  restent telles quelles : l'affinage des moments avant montage (`pipeline/select.py`, sur worker-io) et la description
  TikTok (`caption.py`). On ne déplace pas ces étapes vers le PC : ce serait toucher au pipeline partagé par les clients.
- **Fenêtre de calcul : toute la nuit** ; la passe peut déborder sur la matinée tant que les premiers clips sont
  programmés avant le premier créneau (12 h). Quota de l'abonnement épuisé : la passe continue avec ce qui est prêt.
- **Compte porteur : le compte Clipy de l'utilisateur** (celui relié à TikTok « Clipy.fr »), pas de compte dédié. Les
  vidéos de l'agent sont **marquées** (pour le suivi des passes, le nettoyage, et pour ne pas les confondre avec les
  essais de l'utilisateur). Pas d'`exclude_from_stats` ni d'accès sans limite posés sur ce compte pour l'agent : à
  traiter par le marquage (le constructeur choisit comment ne pas débiter de crédits réels).
- **Le worker du PC ne traite que les tâches de l'agent** pendant les passes, jamais celles des clients (sinon
  l'abonnement personnel analyserait leurs vidéos) : filtre par vidéo marquée.
- **Langue : celle du streamer.** Streamer anglophone (Kai Cenat) : sous-titres et description en anglais ;
  francophones : en français.
- La connexion TikTok (jeton) vit en prod : c'est la prod qui publie.
- Sources : rediffusions Twitch (accès public, pas de rediff réservée aux abonnés).
- Tout est dockerisé.

## Sources

| Streamer | Chaîne Twitch | Langue |
|---|---|---|
| Domingo | domingo | FR |
| Anyme | anyme023 | FR |
| JLTomy | jltomy | FR |
| Kai Cenat | kaicenat | EN |

Seules les **parties GTA 6** d'une rediffusion comptent (un live peut changer de jeu).

## Approches envisagées

**A. Tout sur le PC, une nuit sur deux (retenue).** La prod crée les vidéos sur le compte Clipy, le worker GPU du PC
(déjà branché sur la prod, `compose.gpu.yaml`) les analyse et monte les clips la nuit, la prod choisit et programme.
Gratuit hors abonnement, et ce sont des moments trouvés par Clipy. Inconvénient : le PC doit être allumé.

**B. Le PC repère, RunPod monte.** Moins de code mais paie RunPod pour chaque montage alors que le PC sait le faire.
Écartée.

**C. Partir des clips des spectateurs Twitch.** Très rapide, moments validés par le public, mais ce n'est plus Clipy
qui trouve les moments : la vitrine montre moins bien le produit. Écartée comme source principale ; les pics de clips
des spectateurs (`community_peaks`, déjà codé) peuvent servir de signal dans le score.

Choix de l'utilisateur : **A**, une nuit tous les deux jours, IA par son abonnement pour la recherche des moments,
API pour l'affinage et la description (prod).

## Ce qui existe déjà

- Worker GPU du PC branché sur la prod (`compose.gpu.yaml`, `clipfactory/workers/run.py gpu`), tâches réservées au PC
  (`payload.pc_only`, `queue.claim`), modes GPU `runpod | local | hybride` (`clip gpu mode`).
- Rediffusions Twitch acceptées (`api/videos.py`, profil `twitch`, jeu de la rediff), API Twitch
  (`moments/twitch_api.py` : `archives(login)`, `clips`, `community_peaks`).
- Pré-analyse et propositions de moments par l'IA (`pipeline/preanalyze.py`, `brain/`), choix des moments
  (`moments_choice.choose`), montage, description TikTok générée (`caption.py`).
- Publication directe et programmée (`social.py`, `social_post`, `scheduled_at`), activée en prod depuis le 2026-11-18.
- Notifications Telegram (`pilotage.notify`).

## Déroulé d'une passe (décidé)

1. **Démarrage** (PC, ~1 h du matin, un jour sur deux) : le worker GPU du PC démarre et la passe est lancée côté prod.
2. **Découverte** (prod) : pour chaque chaîne, rediffusions publiées depuis la passe précédente ; ne garder que celles
   qui contiennent du GTA 6.
3. **Analyse** (PC) : chaque rediffusion est ajoutée au compte Clipy et pré-analysée sur le PC (tâches `pc_only`),
   IA via l'abonnement.
4. **Choix automatique** (prod) : parmi les moments proposés (dans les parties GTA 6), choisir ceux à monter sans
   intervention, puis lancer le montage (sur le PC).
5. **Sélection finale et programmation** (prod) : retenir **8 clips** + quelques remplaçants, avec des règles de
   variété : jamais deux fois de suite le même streamer, au plus 2 clips par live ; les programmer sur les deux jours
   suivants aux heures fixes, publication directe publique, commentaires/duos/collages autorisés, description générée.
6. **Fin** : récapitulatif Telegram ; le PC peut s'arrêter.

## Laissé au constructeur

- Comment la passe est déclenchée et suivie (tâche planifiée Windows/WSL qui démarre le worker et appelle un point
  d'entrée admin, commande CLI, boucle dans worker-io…), et comment on évite qu'une passe interrompue laisse des tâches
  ouvertes qui bloquent les déploiements.
- Comment détecter les parties GTA 6 d'une rediffusion (chapitres Twitch, catégorie) et filtrer les moments.
- Le calcul du score final (score des moments, pics des spectateurs, durée idéale) et le nombre de moments montés par
  rediffusion pour limiter le travail du PC.
- Ajouter Claude Code à l'image du worker GPU du PC (ou une variante locale) et y monter les identifiants de
  l'abonnement.
- Comment les vidéos marquées ne consomment pas de crédits réels et restent hors des statistiques.
- Que faire si une passe produit moins de 8 clips (moins de lives, PC éteint) : combler avec les remplaçants, ou
  laisser des créneaux vides, et le dire dans le récapitulatif.
- Les tests : peu, l'utilisateur essaie lui-même (règle du projet), mais la sélection et la programmation (règles de
  variété, heures, fuseau) méritent des tests unitaires.
