# Données de pilotage du choix des clips — design

Date : 2026-10-05. Validé en conversation avec l'utilisateur. Préalable à toute amélioration de l'algorithme qui
choisit les moments (détection E1, propositions d'Opus, bornes de `select`) : mesurer avant de changer.

## 1. But

Récolter, sur le comportement réel des utilisateurs (comptes bêta compris), de quoi mesurer trois défauts et suivre
leur évolution d'une version de l'algorithme à l'autre :
- **A — moments ratés** : un bon moment n'est pas proposé ;
- **B — mauvais moments** : un moment proposé n'intéresse pas ;
- **C — mauvaise coupe** : bon moment, bornes à reprendre.

Hors périmètre : avis explicite (👍/👎) sur les clips (refusé pour l'instant), traceur côté navigateur, vues des clips
publiés sur les réseaux, changements de l'algorithme lui-même.

## 2. Constat (code au 2026-10-05, prod 2bd98ef)

- L'écran de choix (`moments_choice.choose`) ne garde que les **plages** des passages créés (`focus_start_s/end_s`) :
  on ne sait pas quelles propositions ont été cochées, laissées, ni lesquelles étaient cochées d'office.
- Les propositions (`moment`, `proposal=True`) ont `score`, `sources`, `prechecked`, `prompt_version`, mais pas leur
  rang à l'affichage ni la version des réglages de détection.
- Téléchargements (`GET /clips/{id}/render?download=1`), lectures dans la page et retouches de l'éditeur (`PUT
  /clips/{id}/montage`, `POST /clips/{id}/montage/render`) ne laissent aucune trace exploitable.
- L'utilisateur ne peut ni supprimer ni écarter un clip (seul l'admin le peut) : pas de signal de rejet direct.

## 3. Données

### 3.1 Table `feedback_event` (ajout seul, jamais modifiée)
`id`, `at` (heure serveur), `user_id` (FK compte, `ON DELETE CASCADE`), `video_id`, `clip_id`, `moment_id` (FK
`SET NULL`), `kind` (texte court), `data` (JSONB), `algo` (texte, version de l'algorithme). Index sur `(kind, at)`
et `user_id`.

### 3.2 Compte : `exclude_from_stats` (booléen, faux par défaut)
Seuls sont exclus des indicateurs : les comptes du banc d'essai (`clip bench`, marqués à leur création) et ceux que
l'administrateur marque (`clip stats exclude <email>` / `include <email>`). Les comptes bêta (crédits offerts,
illimités) **comptent**. Les événements des comptes exclus sont quand même enregistrés (filtrés à la lecture).

### 3.3 Version de l'algorithme (`algo`)
`<prompt propose>|<empreinte des réglages de détection>|<commit>` : version du prompt `propose` (et `select` pour les
clips), 8 premiers caractères du SHA-256 du fichier de réglages des moments chargé, commit de l'image
(`CF_REVISION` s'il est défini, sinon `dev`). Calculée une fois par processus. Posée sur les propositions au moment
de la pré-analyse (`moment.algo`, nouvelle colonne) et recopiée dans les événements.

## 4. Événements (capturés côté serveur, dans la transaction de l'action)

| `kind` | Où | `data` |
|---|---|---|
| `choice_made` | `moments_choice.choose`, après validation | `proposals` : pour chaque proposition de l'écran `{moment_id, rank, score, prechecked, checked, sources (types), start_s, end_s}` ; `manual` : plages ajoutées à la main `{start_s, end_s}` ; `range` de la recherche |
| `clip_ready` | fin de la QA d'un clip de la chaîne initiale | `start_s`, `end_s`, `duration_s`, `qa_score`, `passage` (bool) |
| `clip_viewed` | `GET /clips/{id}/render` sans `download` (lecture dans la page) | rien ; **au plus un par compte, clip et jour** |
| `clip_downloaded` | `GET /clips/{id}/render?download=1` | `template`, `edited` (montage enregistré ou non) ; au plus un par compte, clip et heure |
| `clip_edited` | `POST /clips/{id}/montage/render` (rendu d'un montage) | `start_delta_s`, `end_delta_s` (bornes du montage − bornes d'origine), `subtitles_changed`, `layout_changed` (champs du montage modifiés par rapport au montage initial), `render_n` (rang du rendu) |

Le rang (`rank`) est la position de la proposition dans la liste affichée (ordre de `GET /me/videos/{id}/moments`,
à partir de 1). `checked` = la proposition fait partie des `moment_ids` validés.

Les propositions cochées sont aussi marquées en base (`moment.selected = True`) pour les requêtes simples.

Un événement qui ne peut pas être écrit ne bloque jamais l'action : erreur journalisée, action poursuivie (écriture
dans un point de sauvegarde `SAVEPOINT` de la transaction).

## 5. Indicateurs — `clip stats`

Commande dans le conteneur api, filtrable par période (`--depuis`, défaut 30 jours) et groupée par `algo` ; comptes
exclus retirés :
- **B** : taux de cochage des propositions (global, par rang 1–3 / 4–6 / 7+, cochées d'office vs non) ; part des
  cochées d'office décochées ; part des clips prêts jamais lus ni téléchargés après 7 jours.
- **A** : plages ajoutées à la main pour 10 propositions affichées ; part des écrans de choix avec au moins un ajout.
- **C** : part des clips retouchés (`clip_edited`) ; décalage médian et moyen du début et de la fin (signé, en s).
- **Global** : part des clips téléchargés, lus ; nombre de comptes et de vidéos derrière chaque chiffre (pour juger
  de la taille de l'échantillon).

Sortie texte lisible ; option `--json` pour un usage ultérieur (page admin).

## 6. RGPD et conservation
- Politique de confidentialité (FR/EN) : une phrase « mesure de l'usage des clips proposés pour améliorer le choix
  des moments ; données internes, jamais revendues ni transmises ».
- Conservation 24 mois : purge des `feedback_event` plus anciens par le fil de surveillance existant (`alerts.watch`,
  ménage déjà en place).
- Effacement avec le compte (clé étrangère `CASCADE`).

## 7. Tests (peu, ciblés)
- Choix de 3 propositions sur 5 (dont une cochée d'office laissée) + 1 ajout manuel → un `choice_made` avec rangs,
  `checked`, `prechecked`, `manual` justes ; `moment.selected` posé.
- Téléchargement deux fois dans l'heure → un seul `clip_downloaded` ; lecture deux fois le même jour → un `clip_viewed`.
- Montage avec bornes décalées → `clip_edited` avec les bons écarts.
- Échec d'écriture d'un événement → l'action réussit quand même.
- `clip stats` sur des événements fabriqués : taux de cochage, ajouts pour 10, décalages ; compte exclu ignoré.
- Migration montante/descendante.

## 8. Livraison
Un plan, une livraison (migration : `feedback_event`, `app_user.exclude_from_stats`, `moment.algo`). Aucun
changement côté RunPod. Les indicateurs deviennent utiles après quelques semaines d'usage réel.
