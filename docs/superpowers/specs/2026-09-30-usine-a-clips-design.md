# Usine à clips — design

Date : 2026-09-30 · Sous-projet 1 sur 5 · Statut : à valider

## 1. Contexte et objectif

Le but du produit est de produire des clips courts verticaux en quasi illimité, pour :

- les publier sur TikTok, YouTube Shorts et Instagram Reels depuis les comptes de l'utilisateur ;
- les soumettre à des campagnes de clipping rémunérées au nombre de vues.

Un prototype jetable (`src/`, `experiments/`) a validé la chaîne technique sur deux vidéos : face caméra en français et vlog en anglais. Cette spec décrit sa version industrialisée, l'**usine à clips** : une vidéo longue entre, des clips 9:16 sous-titrés prêts à valider en sortent, avec leurs métadonnées pour chaque plateforme.

Découpage du produit, dans l'ordre de construction :

1. **Usine à clips** : cette spec.
2. Interface de validation.
3. Campagnes et sources.
4. Publication.
5. Suivi des performances.

## 2. Périmètre

**Inclus**

- Soumission d'une vidéo (URL ou fichier local) avec un profil.
- Transcription.
- Sélection des moments par un modèle de langage, avec un nombre de clips qui dépend de la qualité.
- Métadonnées par plateforme.
- Cadrage 9:16 avec suivi des personnes.
- Rendu selon un modèle de style.
- Contrôle automatique.
- Ligne de commande et API.
- Journal et mesures.

**Exclus**, renvoyé aux sous-projets suivants :

- l'interface web de validation (sous-projet 2) ;
- la gestion des campagnes, de leur rémunération et de la surveillance de chaînes sources (sous-projet 3) ;
- la connexion aux comptes et la publication (sous-projet 4) ;
- la remontée des vues et des revenus (sous-projet 5) ;
- la traduction et le doublage.

## 3. Décisions

| Sujet | Décision |
|---|---|
| Hébergement | PC de l'utilisateur (RTX 5070, 12 Go, WSL2), tout en Docker Compose. Rien n'est lié à la machine : le worker GPU peut être déplacé sur un serveur. |
| Langue | Les clips (sous-titres et métadonnées) restent dans la langue de la vidéo, détectée automatiquement. |
| Cerveau | Modèle de langage interchangeable. Par défaut : Claude Code en mode non interactif (`claude -p`) avec l'abonnement de l'utilisateur. Autre option : l'API Anthropic avec une clé. Le choix se fait par configuration. |
| Nombre de clips | Chaque moment reçoit une note de 0 à 10. On garde ceux qui atteignent le seuil du profil, dans la limite de son plafond. |
| Métadonnées | Titre, description et hashtags pour chaque plateforme, plus les éléments imposés par le profil. |
| Style | Modèles de style rattachés à un profil (compte ou campagne). |
| Architecture | Services légers autour de PostgreSQL, qui sert aussi de file d'attente. Un worker GPU, un worker léger, une API FastAPI, une ligne de commande. |

## 4. Architecture

Services du `compose.yaml` :

| Service | Rôle | GPU |
|---|---|---|
| `db` | PostgreSQL 16 : données et file d'attente | non |
| `api` | FastAPI : soumission, consultation, modification des clips | non |
| `worker-gpu` | Transcription, analyse visuelle, rendu, contrôle. Une tâche à la fois. | oui |
| `worker-io` | Téléchargement, appels au cerveau. Plusieurs tâches en parallèle, avec un débit limité. | non |

La ligne de commande `clip` passe par l'API.

Stack technique :

- Python 3.12 ;
- SQLAlchemy 2 et Alembic pour la base et ses migrations ;
- FastAPI et Pydantic pour l'API ;
- Typer pour la ligne de commande ;
- faster-whisper, OpenCV (YuNet), Ultralytics YOLO sur torch cu128, RapidOCR ;
- ffmpeg et libass pour le rendu.

Une seule image de base contient ffmpeg et Python. L'image GPU y ajoute torch (cu128, requis par les GPU Blackwell). Cette image GPU dépasse 20 Go, les services sans GPU ne l'utilisent donc pas.

## 5. Pipeline

Chaque étape :

- est une **tâche** de la file ;
- lit ses entrées en base et sur disque ;
- écrit son résultat dans un fichier temporaire, puis le renomme de façon atomique ;
- enregistre l'état et la durée dans `task` ;
- peut être relancée seule.

Chaque résultat porte la **version** du pipeline et, pour les étapes du cerveau, celle du prompt.

### 5.1 Par vidéo

1. **`ingest`** (worker-io)
   - Entrée : URL (yt-dlp, runtime JS deno) ou fichier local.
   - Sortie : `data/videos/<id>/source.mp4`, plus la durée, la cadence, la résolution, le titre et la chaîne.
   - Empreinte SHA-256 du fichier. Une vidéo déjà traitée n'est pas retraitée : sa soumission renvoie l'existante.
2. **`transcribe`** (worker-gpu)
   - Modèle faster-whisper configurable (par défaut `large-v3`).
   - Langue détectée automatiquement, horodatage de chaque mot.
   - L'audio est décodé par ffmpeg et transmis sous forme de tableau. L'API fichier est incompatible avec la version de PyAV installée.
   - Les morceaux de mots sans espace initial sont recollés (`l'` + `IA`).
   - Sortie : `transcript.json`.
3. **`select`** (worker-io, cerveau)
   - Entrée : la transcription horodatée et les règles du profil.
   - Sortie : les moments candidats, chacun avec :
     - `start`, `end`, en secondes, ancrés sur des mots existants ;
     - `score` (0–10) et `hook` ;
     - `reason` ;
     - `title_idea`, une idée de titre de travail ;
     - `flags`, par exemple `sponsor` ou `sensitive`.
   - On retient les moments dont la note atteint `min_score` et sans drapeau exclu par le profil, dans la limite de `max_clips`, par note décroissante.
   - Deux moments retenus ne peuvent pas se chevaucher de plus de 20 %.
4. **`metadata`** (worker-io, cerveau)
   - Un seul appel pour tous les moments retenus d'une vidéo.
   - Sortie : une ligne `clip_metadata` par clip et par plateforme du profil.
   - Les éléments imposés par le profil sont ajoutés de façon **déterministe** après l'appel, pas laissés au modèle.

### 5.2 Par clip

5. **`refine`** (worker-gpu)
   - On part du premier et du dernier mot du moment.
   - La coupe tombe sur la fenêtre de 40 ms la plus silencieuse, entre le mot voisin et le mot du clip, alignée sur une image.
6. **`analyze`** (worker-gpu), sur la plage du clip uniquement, en basse résolution (640×360) :
   - **Coupes** : on combine deux signaux. Le premier est la corrélation d'histogrammes HSV (< 0,55). Le second est un saut de différence de pixels : écart moyen supérieur à 18 et à 3 fois la médiane des 12 images voisines. Un plan dure au moins 6 images.
   - **Détections** : YOLO pour les corps (GPU) et YuNet pour les visages, sur chaque image.
   - **Suivi** : association des personnes d'une image à l'autre par recouvrement de leurs boîtes. Le point suivi est le visage s'il est visible, sinon une tête estimée à 12 % du haut du corps. Une piste ne compte comme **personne** que si son visage est vu sur au moins 30 % de ses images. Les autres pistes servent seulement de relais ou de cadrage de secours.
   - **Trajectoire de la caméra** : les trous sont comblés par interpolation, puis on applique un filtre médian sur 5 images, une zone morte de ±3,5 % de la largeur, et un lissage gaussien de 0,35 s dans les deux sens (le traitement étant en différé, il n'introduit pas de retard).
   - **Cadrage image par image** : voir le §7.
   - **Textes incrustés** : RapidOCR, une image sur 5, sur la bande basse (au-delà de 62 % de la hauteur). Sur ces intervalles, le cadre zoome au-dessus du texte, avec une hauteur au plus de 800 px source.
   - **Captures d'écran** : un plan sans personne dont le contenu utile est entouré de noir est affiché en entier, resserré sur la zone utile, sur un fond flou.
   - Sortie : `clips/<id>/plan.json`, qui donne le cadrage de chaque image et ne dépend pas du style.
7. **`render`** (worker-gpu), pour chaque couple (clip, modèle de style) :
   - décodage de la source, recadrage image par image en Python, puis envoi à ffmpeg ;
   - sous-titres ASS du modèle ; sur les images en écran partagé, ils passent sur la jonction ;
   - normalisation du volume à −14 LUFS ;
   - encodage x264 (par défaut) ou NVENC (option).
   - Sortie : `renders/<modèle>.mp4`.
8. **`qa`** (worker-gpu)
   - Contrôles :
     - retranscription du début et de la fin du clip (langue automatique) ;
     - part d'images sans personne ni capture d'écran ;
     - sous-titres qui dépassent la largeur utile ;
     - volume sonore ;
     - format (1080×1920, cadence de la source).
   - Sortie : `qa_score`, `qa_report` et une planche d'images sur toute la durée (`qa.png`).
   - Le clip passe à l'état `to_review`, ou `auto_rejected` si un contrôle bloquant échoue.

Les tâches du §5.2 s'enchaînent pour chaque clip. Des clips différents peuvent se suivre sans attendre la fin des autres.

## 6. Cerveau

Il s'agit d'une interface `Brain` à deux implémentations :

- `ClaudeCodeBrain` appelle `claude -p` avec :
  - `--model` fixé par la configuration ;
  - aucun outil autorisé ;
  - `--output-format json` et `--json-schema`.

  L'authentification se fait par la variable `CLAUDE_CODE_OAUTH_TOKEN`, générée une fois avec `claude setup-token` et placée dans `.env`, jamais dans le dépôt.
- `AnthropicApiBrain` appelle l'API Messages avec `ANTHROPIC_API_KEY`, en sortie structurée.

Règles communes :

- **Prompts versionnés.** Les prompts sont des fichiers (`prompts/select/v1.md`, `prompts/metadata/v1.md`). Leur version est enregistrée sur chaque résultat et dans `brain_call`.
- **Validation.**
  - Toute réponse est validée par Pydantic.
  - Les bornes doivent correspondre à des mots de la transcription, avec une tolérance de 0,3 s.
  - Une réponse invalide donne lieu à une seule nouvelle demande, qui renvoie l'erreur au modèle.
  - Au-delà, le moment est écarté et l'écart est journalisé.
- **Quota.**
  - La limite d'usage de l'abonnement (fenêtres glissantes et plafond hebdomadaire) est partagée avec l'usage interactif de l'utilisateur.
  - Quand la limite est atteinte, le worker-io **suspend les tâches du cerveau jusqu'à l'heure de réinitialisation**, au lieu de les faire échouer.
  - Un débit maximum est configurable (appels par heure), pour garder du quota pour le reste.
- **Conditions d'utilisation.** L'usage de l'abonnement est réservé à l'automatisation personnelle. Si l'outil est un jour proposé à des tiers, passer à `AnthropicApiBrain` est obligatoire.

## 7. Règles de cadrage

Elles ont été validées par l'utilisateur sur le clip des tractions et s'appliquent par image, dans chaque plan :

- **0 personne** :
  - capture d'écran : affichée en entier ;
  - sinon : cadrage centré sur la plus grande piste de corps, à défaut sur le centre.
- **1 personne** : cadre 9:16 pleine hauteur qui la suit.
- **2 personnes** :
  - **Une seule présente**, l'autre n'étant pas détectée dans les ±6 images : on la montre seule en plein cadre.
  - **Dominance**, quand la surface de l'une dépasse 2,5 fois celle de l'autre (rapport lissé par une médiane sur 1,5 s) : on montre la dominante seule. On ne sort de cet état que si le rapport repasse sous 1,6.
  - **Les deux tiennent dans le cadre**, écart et taille inférieurs à 90 % de la largeur du cadre : un seul cadre, centré sur leur milieu.
  - **Sinon : écran partagé.** La personne de gauche va en haut, chaque panneau (1080×960) suit sa personne, son visage occupe environ 28 % de la largeur du panneau.
- **Durée minimale d'un cadrage : 0,8 s.** Un cadrage plus court est absorbé par le précédent. On passe d'un cadrage à l'autre par une coupe franche.
- Tous les seuils sont des paramètres de configuration.

## 8. Modèle de données

| Table | Champs principaux |
|---|---|
| `profile` | `id`, `name` (unique), `template_id`, `platforms` (tiktok, youtube, instagram), `rules` (jsonb : `min_duration_s`, `max_duration_s`, `min_score`, `max_clips`, `excluded_flags`, `required_hashtags`, `required_mentions`, `caption_suffix`) |
| `template` | `id`, `name` (unique), `config` (jsonb : police, taille, couleurs normale et surlignée, contour, position verticale, mots par groupe, caractères maximum par groupe, bandeau titre oui/non et son style) |
| `video` | `id`, `url`, `sha256` (unique), `title`, `channel`, `duration_s`, `fps`, `width`, `height`, `language`, `profile_id`, `state`, `created_at` |
| `moment` | `id`, `video_id`, `start_s`, `end_s`, `score`, `hook`, `reason`, `title_idea`, `flags`, `selected`, `rejection_reason`, `prompt_version` |
| `clip` | `id`, `moment_id`, `start_s`, `end_s` (ajustées), `plan_path`, `plan_version`, `qa_score`, `qa_report` (jsonb), `state` (`analyzing`, `to_review`, `auto_rejected`, `approved`, `rejected`, `published`) |
| `clip_metadata` | `clip_id`, `platform`, `title`, `description`, `hashtags` (text[]), `edited` (bool), `prompt_version` |
| `render` | `id`, `clip_id`, `template_id`, `path`, `duration_s`, `size_bytes`, `created_at` |
| `task` | `id`, `kind`, `video_id` ou `clip_id`, `payload` (jsonb), `state` (`pending`, `running`, `done`, `failed`, `waiting_quota`), `attempts`, `lease_until`, `not_before`, `error`, `started_at`, `finished_at` |
| `brain_call` | `id`, `task_id`, `backend`, `model`, `prompt_version`, `duration_ms`, `input_tokens`, `output_tokens`, `ok`, `error` |

Les tables `campaign` et `account` des sous-projets 3 et 4 pointeront vers `profile`. L'usine ne dépend pas d'elles.

## 9. File d'attente et erreurs

- **Prise de tâche.**
  - Un worker prend une tâche avec `SELECT … FOR UPDATE SKIP LOCKED`, parmi les tâches `pending` dont le `not_before` est passé, et la réserve 10 minutes (`lease_until`), avec prolongation régulière pendant le travail.
  - Une réservation expirée remet la tâche en `pending`.
  - Le worker-gpu ne prend que les tâches GPU ; le worker-io prend les autres.
- **Traitement des erreurs.**

  | Cas | Traitement |
  |---|---|
  | Erreur passagère (réseau, yt-dlp, cerveau indisponible) | Nouvelle tentative après 1, puis 5, puis 25 minutes. Échec après 3 tentatives. |
  | Quota du cerveau atteint | La tâche passe en `waiting_quota`, avec `not_before` fixé à l'heure de réinitialisation. |
  | Erreur définitive (vidéo privée ou supprimée, fichier illisible) | La tâche passe en `failed` avec la raison, sans nouvelle tentative. |
  | Échec du contrôle automatique | Le clip passe en `auto_rejected` avec la raison, et reste consultable. |

- Une étape relancée écrase son résultat et invalide les étapes qui en dépendent : relancer `analyze` refait `render` et `qa`.

## 10. Interfaces

**Ligne de commande**

- `clip add <url|fichier> --profile <nom>` : soumettre une vidéo. Un fichier local doit se trouver dans `data/inbox/`, monté dans les conteneurs ; la ligne de commande l'y copie au besoin ;
- `clip status [<video>]` : suivre l'avancement ;
- `clip list --state to_review` : lister les clips selon leur état ;
- `clip rerender <clip> --template <nom>` : refaire le rendu dans un autre style ;
- `clip regen-meta <clip>` : régénérer les métadonnées ;
- `clip retry <task>` : relancer une tâche.

**API**

- `POST /videos` avec `{url|path, profile}` : soumettre une vidéo ;
- `GET /videos/{id}` : obtenir son état et ses clips ;
- `GET /clips?state=` : lister les clips par état ;
- `GET /clips/{id}` : obtenir le détail d'un clip, ses métadonnées et son rapport de contrôle ;
- `PATCH /clips/{id}` : changer l'état ou modifier les métadonnées ;
- `GET /clips/{id}/render?template=` : récupérer le fichier vidéo ;
- `GET /clips/{id}/qa.png` : récupérer la planche de contrôle ;
- `GET /tasks?state=` : lister les tâches par état.

Les profils et les modèles de style sont définis dans des fichiers YAML versionnés (`config/profiles/*.yaml`, `config/templates/*.yaml`), chargés en base au démarrage. Les limites de chaque plateforme (longueur du titre, de la légende, nombre de hashtags) sont dans `config/platforms.yaml`. Leurs valeurs initiales sont relevées dans la documentation officielle de chaque plateforme au moment de l'implémentation, et les métadonnées sont tronquées ou rejetées selon ces limites.

## 11. Stockage

- Les fichiers sont rangés sous `data/videos/<video_id>/` : `source.mp4`, `transcript.json`, puis `clips/<clip_id>/plan.json`, `renders/<modèle>.mp4` et `qa.png`.
- Une tâche quotidienne, planifiée par le worker-io, supprime les `source.mp4` au-delà de `retention_days` (30 par défaut), sauf pour les vidéos qui ont encore des tâches en cours. Les rendus et plans sont conservés.
- `data/` et les modèles téléchargés ne sont jamais dans git.

## 12. Performance et mesures

- Chaque tâche enregistre sa durée. `clip status` affiche la répartition par étape.
- **Objectif** : pour une vidéo de 30 minutes, les clips sont prêts à valider en 15 minutes au plus, en temps de traitement hors attente du quota, sur la RTX 5070.
- Points de référence mesurés sur le prototype :

  | Étape | Mesure |
  |---|---|
  | Transcription d'une vidéo de 30 min | 253 s |
  | Analyse et rendu avec suivi | 255 s pour un clip de 75 s |

## 13. Tests

- **Tests unitaires** (pytest, sans GPU) :
  - ajustement des bornes ;
  - recollage des mots ;
  - regroupement et dimensionnement des sous-titres ;
  - détection des coupes sur des séquences synthétiques ;
  - trajectoire de la caméra ;
  - choix du cadrage : présence, dominance, hystérésis, durée minimale ;
  - retenue des moments : seuil, plafond, chevauchement ;
  - application des règles du profil et des limites des plateformes ;
  - machine à états des tâches.
- **Tests de la file** : sur un vrai PostgreSQL en conteneur, avec prise de tâche concurrente, expiration de réservation et attente de quota.
- **Tests de référence** (marqueur `gpu`) :
  - sur des extraits de 20 à 40 s des deux vidéos de test, conservés en local hors de git ;
  - on vérifie des propriétés du plan avec des tolérances : coupes attendues, cadrage des tractions sur une seule personne, zoom sur les textes incrustés.
- **Cerveau** : simulé dans tous les tests par des réponses enregistrées.
- **Jeu d'évaluation** (`eval/`) : des moments validés à la main sur les vidéos de test, pour comparer deux versions de prompt. Il n'est pas lancé en intégration continue.
- **Test de bout en bout** : une vidéo courte, soumise par la ligne de commande, jusqu'à l'état `to_review`, dans Docker avec le GPU.
- **Méthode** : développement guidé par les tests pour toute logique nouvelle.

## 14. Critères de succès

1. `clip add <url> --profile <nom>` sur une vidéo de 30 minutes produit, sans intervention, des clips en `to_review`. Chacun a son rendu, ses métadonnées pour les 3 plateformes et sa planche de contrôle.
2. Sur les deux vidéos de test, les clips produits ont au moins la qualité de ceux du prototype :
   - coupes non tronquées à la retranscription ;
   - pas de panneau vide ;
   - textes incrustés masqués sur les plans avec visage ;
   - tractions cadrées sur Sara seule.
3. Relancer le rendu avec un autre modèle de style ne relance ni la transcription, ni la sélection, ni l'analyse.
4. Quand le quota du cerveau est atteint, le travail reprend de lui-même après la réinitialisation, sans perte.
5. Un arrêt brutal du worker pendant une tâche n'entraîne ni perte ni doublon.
6. L'objectif de performance du §12 est atteint.

## 15. Risques

- **Droits** : l'usine ne vérifie pas qu'on a le droit d'exploiter une vidéo. C'est la responsabilité de l'utilisateur. Les campagnes fournissent l'autorisation, les autres sources non.
- **Quota partagé** : un usage intensif de l'usine réduit le quota disponible pour l'usage interactif de Claude Code. Le débit maximum configurable limite ce risque.
- **Sélection sur le texte seul** : les moments surtout visuels, sans dialogue, peuvent être manqués.
- **Seuils de cadrage réglés sur un seul clip** : ils sont configurables, et les tests de référence détecteront les régressions.
