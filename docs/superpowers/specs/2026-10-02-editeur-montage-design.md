# Éditeur de montage avec rendu final — design

Date : 2026-10-02 · Sous-projet A du SaaS (A → C → B → D) · Statut : à valider

## 1. Contexte et objectif

L'usine à clips produit des clips 9:16 sous-titrés automatiquement. Le produit devient un **SaaS pour clippeurs** (clippeurs de campagnes et créateurs/streamers), vendu par abonnement mensuel à crédits (1 crédit = 1 minute de vidéo source) avec packs de crédits, lancé en bêta privée.

Un prototype jetable d'éditeur (`clipfactory/editor/`, page `/editor/<clip>`) a validé l'idée : timeline, aperçu en direct, retouches. Ses limites : l'aperçu redessine tout en JavaScript (la cascade d'accroche et le glitch n'y figurent pas) et les retouches ne sont pas reprises par le rendu.

Ce sous-projet en fait la version réelle : **un éditeur web dont chaque retouche est appliquée par le moteur au rendu final**, avec un aperçu fidèle.

Découpage du SaaS, dans l'ordre de construction :

- **A. Éditeur + rendu final** : cette spec.
- C. Campagnes : règles par campagne appliquées à tous ses clips.
- B. Rediffs Twitch : vidéos de plusieurs heures, mise en page webcam en haut / jeu en bas.
- D. Socle SaaS : comptes, espaces, crédits, abonnement et packs (Stripe), site, mise en ligne, calcul serverless avec option « mon PC ».

## 2. Périmètre

**Inclus**

- Retouches : bornes (élargissables jusqu'à 30 s), cadrage par segment avec découpe, mots (texte, moment, masquage), style (modèle + réglages modifiés), titre, mot-clé de l'accroche, bandes de texte, B-roll importé, musique importée.
- Application de toutes les retouches par le moteur au rendu final, son compris (baisse automatique de la musique sous la voix).
- Aperçu fidèle : même fichier de sous-titres que le rendu, affiché par JASSUB (libass dans le navigateur).
- Éditeur Next.js + TypeScript : timeline, panneaux, annuler/rétablir, enregistrement automatique, rendu et suivi, téléchargement.
- API FastAPI pour l'éditeur.

**Exclus**

- Comptes, droits d'accès, crédits, paiement, mise en ligne : sous-projet D. L'éditeur tourne en local, derrière l'API liée à 127.0.0.1, comme aujourd'hui.
- Images clés de cadrage (panoramique dans un plan).
- Bibliothèque de B-roll ou de musiques intégrée : on importe ses propres fichiers.
- Publication directe sur les plateformes.
- Édition à plusieurs en même temps : un conflit de version est signalé, pas fusionné.

## 3. Décisions

| Sujet | Décision |
|---|---|
| Fidélité de l'aperçu | un seul générateur de sous-titres (ASS) côté serveur, utilisé par l'aperçu (JASSUB) et par le rendu (ffmpeg/libass) |
| Cadrage | segments en temps source avec type, position et zoom ; découpe d'un segment en deux |
| Bornes | élargissables jusqu'à 30 s de chaque côté ; analyse automatique de la plage ajoutée avant le rendu |
| Musique | volume réglable + baisse automatique quand la voix parle (sidechain) |
| Stockage des retouches | en base, un montage par clip, numéro de version (concurrence optimiste) |
| Contrôle qualité d'un clip monté | informatif : avertissements, pas de rejet automatique |
| Coût | refaire un rendu monté est gratuit (aucun crédit) |
| Techno web | Next.js (App Router) + TypeScript, frontal seulement ; FastAPI reste le serveur |

## 4. Architecture

```
navigateur (Next.js, service « web »)
   │  JSON / vidéo par plages
   ▼
API FastAPI ── base PostgreSQL (montage, clips, tâches)
   │  file de tâches
   ▼
worker GPU : analyze (plage élargie) → render (montage appliqué) → qa (informatif)
```

- Nouveau service Docker `web` : Next.js en mode développement (rechargement à chaud), lié à 127.0.0.1:3010, qui appelle l'API sur le réseau Docker.
- Le prototype (`clipfactory/editor/`) est retiré une fois l'éditeur réel en place.

## 5. Modèle du montage

Nouvelle table `clip_edit` : `clip_id` (unique), `version` (entier, +1 à chaque enregistrement), `data` (JSON validé par le modèle `Montage`), `updated_at`.

`Montage` (pydantic), tous les temps en secondes **source** :

| Champ | Contenu |
|---|---|
| `trim` | `start`, `end` ; au plus 30 s au-delà des bornes du clip d'origine de chaque côté ; durée entre 5 et 180 s, indépendamment des limites du profil (qui ne servent qu’au choix automatique) |
| `framing` | liste de segments `{start, end, layout?, x?, zoom?}` ; un champ absent garde la valeur automatique ; segments sans chevauchement |
| `words` | corrections indexées par position dans la transcription : `{text?, start?, end?, hidden?}` |
| `style` | `template` (nom) + `overrides` : uniquement les champs de `TemplateConfig` modifiés (validés contre `TemplateConfig`) |
| `title` | `text?`, `enabled?` |
| `hook_keyword` | mot-clé de l'accroche (remplace celui du cerveau) |
| `bands` | `{text, start, end, y, font, bold, size, color, background, padding, full_width}` |
| `broll` | `{asset, start, end, fit: cover\|contain, sound, offset}` |
| `music` | `{asset, start, end, offset, volume}` + `voice_volume` global |

Règles :

- Le montage ne contient que les écarts à l'automatique ; « revenir à l'automatique » retire l'écart.
- Les fichiers importés vont dans `data/videos/<vidéo>/clips/<clip>/assets/` : B-roll (image ou vidéo) ≤ 200 Mo, musique ≤ 50 Mo ; type vérifié par ffprobe à l'import ; nom assaini.
- Enregistrer avec une `version` périmée renvoie `409` ; l'éditeur propose de recharger.

## 6. Moteur : version effective d'un clip

Le rendu d'un clip qui a un montage calcule, dans cet ordre :

1. **Plage** : si `trim` sort de la plage couverte par `plan.json`, une tâche `analyze` est d'abord enchaînée sur la nouvelle plage (le plan est recalculé pour toute la plage ; les segments de cadrage, en temps source, restent valides).
2. **Plan effectif** : pour chaque image, le segment de `framing` qui la couvre remplace `layout`, `x`, `zoom` ; `STACK` n'est accepté que là où le plan a deux personnes (sinon refus à l'enregistrement).
3. **Mots effectifs** : mots de la transcription dans `trim`, corrections appliquées, mots masqués retirés.
4. **Modèle effectif** : `TemplateConfig` du modèle choisi + `overrides` ; titre et mot-clé du montage s'ils sont définis.
5. **Sous-titres** : `build_ass` (sous-titres, accroche en cascade, glitch, titre) + événements de bandes, chacune avec son style ASS (police, taille, couleur, fond en BorderStyle 3). Ce même générateur sert l'aperçu (§ 8).
6. **Image** : composition actuelle, puis le B-roll remplace l'image sur son intervalle (`cover` : plein écran recadré ; `contain` : image entière sur fond flou, comme `fit_box`) ; images fixes décodées une fois, vidéos décodées à la cadence du clip ; les sous-titres restent par-dessus.
7. **Son** : voix (loudnorm −14 LUFS) × `voice_volume` + effets de l'accroche + musiques (découpe, décalage, volume, baisse sous la voix par `sidechaincompress` avec la voix en entrée de commande) + son du B-roll si activé ; `alimiter` final.
8. **Sortie** : la vidéo remplace `renders/<modèle>.mp4` du clip (écriture atomique), avec `debug-<modèle>.mp4` et `qa.png`.
9. **Contrôle** : mêmes vérifications qu'aujourd'hui, mais un clip monté reste en `to_review` ; les échecs deviennent des avertissements affichés dans l'éditeur.

## 7. API pour l'éditeur

| Méthode | Route | Rôle |
|---|---|---|
| GET | `/clips/{id}/editor` | clip, plan, mots (plage + 30 s), modèles, polices (avec échelle libass), montage et version, fichiers importés, état de la source |
| GET | `/videos/{id}/source` | vidéo source, requêtes par plages (206) |
| PUT | `/clips/{id}/montage` | enregistre le montage (`version` attendue) ; 409 si périmée ; 422 si incohérent |
| POST | `/clips/{id}/montage/preview.ass` | fichier ASS du montage envoyé (non enregistré), pour l'aperçu |
| PUT | `/clips/{id}/assets/{nom}` | import brut d'un fichier (type et taille vérifiés) |
| GET | `/clips/{id}/assets/{nom}` | lecture d'un fichier importé |
| GET | `/fonts/{nom}` | fichier de police (pour JASSUB et l'interface) |
| POST | `/clips/{id}/montage/render` | met en file analyze (si besoin) + render + qa ; renvoie la tâche |
| GET | `/tasks/{id}` | suivi (étape, état, erreur) ; lien de la vidéo à la fin |

## 8. Éditeur (Next.js)

- **Aperçu** : élément vidéo masqué + canvas 1080×1920 où le cadrage est dessiné avec les formules du moteur (`single_rect`, `stack_rects`, `fit_box`), B-roll par-dessus, puis la couche JASSUB qui affiche l'ASS renvoyé par `preview.ass` (régénéré 150 ms après la dernière retouche), avec les polices servies par `/fonts`.
- **Timeline** : pistes Clip, Cadrage, Sous-titres, Bandes, B-roll, Musique ; zoom ; glisser, redimensionner ; touche C : couper le segment de cadrage à la tête de lecture ; zones hors du clip assombries.
- **Panneaux** : Sélection (réglages de l'élément), Style (modèle de départ + réglages, « réinitialiser » par champ), Ajouter (bande, B-roll, musique), fichiers importés.
- **Confort** : annuler/rétablir (historique des montages), enregistrement automatique 2 s après la dernière retouche, espace (lecture), flèches (image par image).
- **Rendu** : bouton « Rendre », progression (analyse, rendu, contrôle), avertissements du contrôle, lecture et téléchargement du résultat.

## 9. Erreurs

| Cas | Comportement |
|---|---|
| Fichier importé illisible, mauvais type, trop gros | refus à l'import (415 / 413) avec message |
| Montage incohérent (élément hors des bornes, segments qui se chevauchent, STACK impossible, bornes > 30 s) | 422 à l'enregistrement, champ fautif indiqué |
| Conflit de version | 409 ; l'éditeur propose de recharger |
| Rendu en échec | erreur affichée ; la vidéo précédente reste ; relance possible |
| Source supprimée (rétention) | éditeur en lecture seule avec un message dès l'ouverture |

## 10. Tests

- **Modèle** : validation du `Montage` (bornes, chevauchements, overrides inconnus, STACK).
- **Moteur** : un test par retouche sur de petites vidéos générées — cadrage par segment et découpe, mots corrigés et masqués, style surchargé, bandes, B-roll image et vidéo (cover/contain), musique avec baisse sous la voix (niveau plus bas pendant la voix), bornes élargies (analyse enchaînée).
- **Fidélité** : `preview.ass` et l'ASS du rendu sont identiques pour un même montage.
- **API** : version et 409, imports refusés, rendu mis en file.
- **Éditeur** : tests dans un navigateur automatique (image Playwright dans Docker) : ouvrir, retoucher, enregistrer, recharger, rendre, télécharger.

## 11. Critères de succès

- Sur un clip réel, une retouche de chaque type est visible dans l'aperçu puis identique dans la vidéo finale (comparaison d'images aux mêmes instants).
- L'aperçu des sous-titres se met à jour en moins de 300 ms après une retouche.
- Rendu d'un clip monté de 60 s en moins de 2 minutes sur la RTX 5070 (hors analyse de bornes élargies).
- Aucune retouche perdue : rechargement de la page, conflit de version et rendu en échec testés.

## 12. Risques

- **JASSUB** : poids de la bibliothèque et chargement des polices dans le navigateur ; repli prévu : aperçu sans sous-titres plutôt que des sous-titres faux.
- **Performances de l'aperçu** : décodage vidéo et canvas sur des sources 1080p ; à mesurer tôt.
- **Bornes élargies** : l'analyse ajoutée allonge le rendu (environ 1 à 2 min) ; à afficher clairement.
- **Droits sur les fichiers importés** : B-roll et musiques sous la responsabilité de l'utilisateur ; à préciser dans les conditions du SaaS (sous-projet D).
