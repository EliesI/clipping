# E — Détection des moments forts et écran de choix — conception

Date : 2026-10-04 · Branches : `feat/detection-moments` (E1), puis une branche par étape (tirées de `develop`)

## 1. Intention

Aujourd'hui la sélection ne lit que le **texte** de la transcription (Opus, blocs de 40 min) : une réaction forte avec
peu de mots (cri, rire, chat qui s'emballe) est ratée, et l'utilisateur paie toute la vidéo. Objectif : repérer les
moments forts avec plusieurs signaux, les montrer à l'utilisateur, ne traiter (et ne faire payer) que ceux qu'il garde,
et mesurer la qualité de la détection sur un banc de test.

Décisions de l'utilisateur :
- signaux : **clips des spectateurs** (tous affichés), **« clippez ça »** dit par le streamer, **grosses actions** vues
  par le **chat**, le **son** et la réaction du streamer ; l'image du jeu n'est pas analysée (voir §9) ;
- **écran de choix pour toutes les sources longues** (rediffs Twitch, YouTube, fichiers) : liste **pré-cochée**,
  l'utilisateur décoche, coche, ajoute un passage à la main ; seuls les passages cochés sont traités ;
- vidéo courte (≤ durée max d'un clip du profil, ex. clip Twitch) : traitée directement, comme aujourd'hui ;
- la liste s'affiche **d'un coup** après un **écran d'avancement** ; on peut fermer la page (e-mail « tes moments sont
  prêts ») ; un écran d'avancement aussi pour le **rendu** (barre par clip, temps restant) ;
- **tarification** : 1 clip créé = **6 crédits** (≤ 90 s) ; pré-analyse incluse par mois : Découverte **1,5 h**,
  Clippeur **5 h**, Pro **15 h**, packs seuls 0 h (remise à zéro au renouvellement, non reportée) ; au-delà
  **1 crédit pour 2 min** analysées (minute commencée) ; retouches gratuites ;
- banc de test sur les rediffs de **vladede, zapokk, itachi, poach, rebeudeter** ; référence = clips des spectateurs ;
- livraison en 3 étapes, **E1 d'abord** ; rendu : on garde **x264** (NVENC testé : même vitesse, fichiers ×2).

Marges estimées en pleine consommation (RunPod : 0,07 €/clip, 0,30 €/h de pré-analyse) : Découverte 78 %,
Clippeur 70 %, Pro 64 %, pack 1 500 68 % ; dépassement de pré-analyse 72–86 %.

## 2. Découpage

| Étape | Contenu | Livrable testable |
|---|---|---|
| **E1** | Signaux, fusion, propositions (Opus), banc `clip eval`, commande `clip moments` | Score chiffré du banc ; liste de moments en ligne de commande |
| **E2** | Pré-analyse dans le pipeline, écran de choix, traitement des seuls passages cochés, nouvelle tarification | Le nouveau parcours sur le site |
| **E3** | Avancement de la pré-analyse et du rendu, e-mail « tes moments sont prêts » | L'attente lisible |

Cette spec détaille **E1** ; E2 et E3 y sont fixés dans leurs décisions (§7, §8) et auront chacun leur plan.

## 3. E1 — Signaux (`clipfactory/moments/`)

Chaque signal renvoie une liste de **pics** `Peak(t: float, strength: float, kind: str, detail: str)` (`t` en secondes
dans la VOD, `strength` normalisée 0–1). Un signal indisponible (API en panne, pas de chat) renvoie `[]` et une raison,
sans faire échouer le reste.

### 3.1 Clips des spectateurs (`twitch_api.py`)
- API Helix officielle, jeton d'application (*client credentials*) avec `CF_TWITCH_CLIENT_ID` / `CF_TWITCH_CLIENT_SECRET`
  (application créée par l'utilisateur sur dev.twitch.tv), renouvelé à l'expiration.
- `Get Videos` (id de la VOD) → chaîne, date de début, durée ; `Get Clips` (`broadcaster_id`, `started_at`/`ended_at`
  couvrant la VOD, pagination, au plus 1 000 clips) ; on garde les clips dont `video_id` = la VOD et `vod_offset` connu.
- Pic : `t = vod_offset + duration/2`, `strength` selon les vues (log, normalisé sur la VOD) ; `detail` = titre du clip.
- Clips proches (< 30 s) regroupés : nombre de clips et vues cumulées.

### 3.2 Chat (`chat.py`)
- Replay du chat par l'API GraphQL publique de Twitch (méthode des outils de téléchargement de chat, non officielle) :
  pagination par curseur, délai entre requêtes, arrêt propre si le format change (signal absent, avertissement).
- **On ne garde pas les messages** : seulement, par seconde, le nombre de messages, le nombre de messages avec émotes
  de rire/choc (liste réglable : KEKW, OMEGALUL, LUL, ICANT, Pog…), le nombre de messages contenant « clip ».
  Aucun pseudo stocké.
- Pic : fenêtre glissante de 10 s dont le débit dépasse **k ×** la médiane des 5 min autour (k réglable), intensité =
  dépassement ; les émotes et « clip » renforcent l'intensité. Le décalage du chat (les spectateurs réagissent après)
  est compensé par un recul réglable (défaut 8 s).

### 3.3 Son (`audio.py`)
- Piste audio seule : yt-dlp `audio_only` (Twitch) ou `bestaudio` (YouTube) ; fichier → ffmpeg `-vn`. Mono 16 kHz.
- Intensité sonore par seconde (ffmpeg `ebur128`, *momentary loudness*). Pic : niveau au-dessus de la médiane glissante
  de 5 min d'au moins X LU (réglable) pendant ≥ 1 s ; intensité = écart.
- Le même fichier audio sert à la transcription (§3.4) : la vidéo n'est jamais téléchargée en entier.

### 3.4 « Clippez ça » (`voice.py`)
- Transcription Whisper (code existant) de la piste audio, sur le GPU.
- Expressions (regex réglables) : clip, clippe(z), clipper, clippé, « fais/faites un clip », « clip ça », « clippez
  ça », « mettez-le en clip »… Pic : `t` = mot trouvé moins un recul (défaut 20 s : on dit « clippez » après le moment).

### 3.5 Fusion (`fuse.py`)
- Tous les pics triés ; pics à moins de 30 s regroupés en **candidat** (début, fin, raisons).
- Score = Σ poids(kind) × intensité, plafonné ; poids, seuils et reculs dans `config/moments.yaml`.
- Mode **aveugle** (banc) : les pics `community_clip` sont exclus de la fusion.

### 3.6 Propositions (`propose.py`, Opus)
- Opus lit la transcription par blocs (comme `select`), **annotée** : aux horodatages des candidats, des marqueurs
  `[chat ×8, rires]`, `[cri]`, `[« clippez »]`, `[14 clips de spectateurs]`.
- Sortie (sorties structurées, `strict_schema`) : moments avec début, fin, note 0–10, titre, raison, candidats couverts.
- Résultat final : moments d'Opus + candidats non couverts dont le score dépasse le seuil (titre par défaut « Moment à
  1:23:10 », raison = ses signaux). Note finale = combinaison note Opus / score des signaux (poids réglable).
- **Pré-cochés** : note finale ≥ seuil réglable, au plus N par heure (réglable, défaut 6/h), tous les regroupements
  de clips de spectateurs (hors mode aveugle).
- Mode **sans IA** (banc, gratuit) : fusion seule, pour régler poids et seuils sans coût Opus.

### 3.7 Commande `clip moments <url|fichier> [--aveugle] [--sans-ia] [--json]`
- Lance tous les signaux puis la proposition, affiche la liste (heure, note, pré-coché, raisons, titre) ; `--json`
  pour la sortie brute. À lancer dans le conteneur `worker-gpu` (Whisper). Pas de base ni de compte en E1.

## 4. E1 — Banc de test `clip eval`

- `clip eval choisir` : pour chaque chaîne de `config/eval/twitch.yaml` (`chaines: [vladede, zapokk, itachi, poach,
  rebeudeter]`), prend les **2 dernières rediffs** de plus de 2 h avec au moins 10 clips de spectateurs et les ajoute
  à la liste `rediffs:` du fichier (id, chaîne, titre, durée, date).
- **Cache** `data/eval/<vod_id>/` : `clips.json`, `chat.json` (compteurs par seconde), `audio.m4a`,
  `transcript.json`, `opus/<version-du-prompt>.json`. Les rediffs Twitch expirent : le cache rend le banc rejouable.
- `clip eval lancer [--sans-ia] [--etiquette X]` : détection en **mode aveugle** sur chaque rediff.
  - **Référence** : regroupements de clips de spectateurs (< 30 s), poids = vues cumulées.
  - **Rappel** : part des regroupements dont le centre tombe dans un moment proposé élargi de 30 s ; pondéré par les
    vues et non pondéré. **Rappel pré-coché** : même mesure sur les seuls pré-cochés.
  - **Moments par heure** (tous, et pré-cochés) ; **coût** IA et GPU par heure de rediff.
  - **Base de comparaison** : le mode « Opus seul » (transcription sans marqueurs = la sélection actuelle) est mesuré
    au premier lancement et gardé comme référence.
  - Rapport par chaîne et total, écrit dans `data/eval/runs/<date>-<etiquette>.json`, avec l'écart au lancement
    précédent.
- Coût d'un lancement complet (~10 rediffs, ~40 h) : ~7 € d'Opus la première fois ; relances gratuites tant que le
  prompt ne change pas (cache par version) ; `--sans-ia` toujours gratuit.

## 5. Critères de réussite d'E1

1. `clip eval lancer` tourne sur les 10 rediffs depuis le cache, sans réseau après le premier passage.
2. Le rappel pondéré aveugle **dépasse nettement** celui du mode « Opus seul » (objectif indicatif : ≥ 75 %), avec
   **≤ 15 moments proposés par heure** et ≤ 6 pré-cochés par heure.
3. Une panne d'un signal (chat indisponible, pas d'identifiants Twitch) donne un résultat dégradé mais complet, et le
   rapport l'indique.
4. `clip moments <url YouTube>` fonctionne avec son, transcription et IA seulement.

## 6. Réglages

- `config/moments.yaml` : poids par signal, seuils, fenêtres, reculs, émotes, expressions « clippez », N pré-cochés
  par heure, poids note Opus / signaux. Lu au lancement ; valeurs par défaut si absent ou invalide (comme
  `landing.yaml`).
- Paramètres : `CF_TWITCH_CLIENT_ID`, `CF_TWITCH_CLIENT_SECRET` (secrets dans `.env` / `.env.prod`).

## 7. E2 — Décisions (plan séparé)

- Ajout d'une vidéo longue → tâche **pré-analyse** (signaux sur le serveur, transcription sur le GPU, propositions) ;
  la vidéo passe à l'état « moments à choisir » ; moments enregistrés dans `moment` avec leurs `sources` (nouvelle
  colonne JSON) et `prechecked`.
- Écran de choix : liste triée, heure, miniature, extrait, raisons, cases pré-cochées, ajout d'un passage à la main,
  coût en direct (« 14 moments · 84 crédits »), bouton « Créer les clips ».
- Validation → yt-dlp ne télécharge **que chaque passage coché ± 45 s** (une petite source par passage) ; l'IA ajuste
  les bornes dans cette marge ; puis analyse, rendu, QA comme aujourd'hui. La transcription de la pré-analyse est
  réutilisée.
- Crédits : 6 par clip réservés à la validation (remboursés si le clip échoue) ; pré-analyse : forfait mensuel
  d'heures puis 1 crédit / 2 min, affichés avant de lancer (« incluse, reste 3 h 20 » ou « 36 crédits ») ; forfait
  restant affiché sous les crédits dans la barre latérale ; le mode Twitch/YouTube actuel (plage payée à la minute)
  disparaît pour les sources longues.

## 8. E3 — Décisions (plan séparé)

- Pré-analyse : étapes affichées (clips trouvés, chat analysé, écoute du son x %, recherche des « clippez »).
- Rendu : barre par clip (« Clip 3/14 : recadrage… 45 % ») et temps restant estimé ; avancement lu depuis les tâches.
- E-mail « tes moments sont prêts » (désactivable comme « clips prêts »).

## 9. Hors périmètre

Analyse de l'image du jeu (kills, victoire à l'écran) : coûteuse sur 6 h ; le chat et le son y réagissent déjà. À
reconsidérer si le banc montre des oublis. Accélération de la fabrication des images au rendu : chantier séparé.

## 10. Risques

- **Chat non officiel** : peut casser sans préavis → signal facultatif, panne visible dans le rapport.
- **Rediffs qui expirent** : cache local du banc ; `clip eval choisir` pour renouveler.
- **Clips des spectateurs comme référence** : ils reflètent ce qui plaît au public, pas tous les bons moments ; une
  liste de moments notés à la main pourra compléter la référence plus tard.
- **Vie privée** : aucun message ni pseudo du chat n'est stocké, seulement des compteurs.

## 11. Tests (E1)

Peu de tests, ciblés : fusion (regroupement, score, mode aveugle) ; détection des pics de chat et de son sur des séries
synthétiques ; regex « clippez » ; calcul du rappel du banc sur un petit jeu fabriqué ; client Helix et chat avec
réponses simulées (pagination, format inattendu → signal absent).
