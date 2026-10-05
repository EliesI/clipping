# Éditeur v2 — cadrage jeu, sous-titres, modèles, webcam, original, timeline — design

Date : 2026-10-05. Demandé par l'utilisateur, validé en conversation : bande de jeu nette recadrée (≈ 70 % de la
largeur du jeu) sur le même jeu flouté, aperçu des modèles **en direct** au survol, et toutes les modifications livrées
ensemble (avec la détection d'intention « clippez » et le retrait du modèle AllanBusiness, déjà sur la branche).
Référence visuelle : TikTok @ourounettv/video/7684627094101314848 (jeu net au centre, ≈ 55-60 % de la hauteur, fond
= même image agrandie et floutée, sous-titres en bas de la bande).

## 1. Constat (code au 2026-10-05)
- Mises en page par image : `S0`, `S1`, `DUO`, `STACK`, `FIT` (plan.py, frame.py) ; `FIT` = zone utile sur fond flou
  (≤ 60 % de la hauteur, box relative). Modèles : `layout: auto | camsplit` ; camsplit = webcam (Video.cam_box) en
  haut, jeu en bas, sans effet des segments de cadrage.
- Sans webcam trouvée, un clip du modèle `gaming` retombe sur le cadrage automatique (gros recadrage plein écran).
- L'aperçu de l'éditeur (Preview.tsx, framing.ts, draw.ts) ne dessine pas camsplit et ne connaît pas `cam_box`.
- Choix du modèle : liste déroulante de noms bruts ; `setTemplate` efface les réglages de style.
- `TemplateConfig.subtitles` existe, sans interrupteur dans l'éditeur.
- `PUT /clips/{id}/montage` avec `montage: null` sait revenir à l'original, aucun bouton ne l'utilise ; un rendu de
  montage remplace le fichier rendu, et `POST /montage/render` refuse sans montage (409).
- Timeline : sélection d'un seul élément ; scission au clavier seulement ; suppression par l'inspecteur ; pas de
  fusion ; les sous-titres sont des mots isolés.

## 2. Cadrage « jeu sur fond flou » (`GAME`)
- **Nouvelle mise en page `GAME`** (valeur de `Layout`, comme les autres) : fond = image source en *cover* sur
  1080×1920, floutée (même traitement que `fit_box`) ; avant-plan = bande recadrée de **`frac` × largeur source**
  (défaut **0,70**), hauteur au ratio de la source, centrée sur `x` (centre du recadrage, défaut 0,5), mise à
  l'échelle sur toute la largeur de sortie et centrée verticalement (décalage vertical `game_band.offset_y`, défaut
  −80 px comme `fit_box`). Un bandeau titre éventuel reste au-dessus (comme les autres mises en page).
- Réglage du modèle `game_band: {frac: 0.5–1.0 = 0.70, offset_y: int = -80}` dans `TemplateConfig` (donc réglable en
  `style.overrides` depuis l'éditeur : curseur « taille de la bande »).
- **Proposé automatiquement** : quand le modèle effectif est `camsplit` et qu'aucune webcam n'est connue
  (`cam_box` vide ou absent), le rendu utilise `GAME` pour tout le clip au lieu du recadrage automatique (segments
  du montage prioritaires). La QA garde son avertissement « webcam non trouvée ».
- **Choisissable dans l'éditeur** : option « Jeu sur fond flou » dans le type de cadrage d'un segment (Inspector),
  avec position `x`.
- Parité Python / navigateur : fonction de rectangles `game_rects(src_w, src_h, out_w, out_h, frac, x, offset_y)`
  dans `frame.py` et `framing.ts`, couverte par la fixture partagée `framing.json`.

## 3. Sous-titres activés / désactivés
Interrupteur « Sous-titres » en tête des réglages de sous-titres (StylePanel) = override `subtitles` ; réglages de
sous-titres grisés quand désactivés ; le titre et l'accroche ne bougent pas. Conservé quand on change de modèle (§4).

## 4. Sélecteur de modèle en cartes, aperçu en direct au survol
- Modèles restants : `classic`, `minimal`, `gaming`. Champs `label` et `description` (FR/EN via `web/messages`,
  clé `editor.templates.<nom>` ; repli sur le nom).
- StylePanel : grille de cartes (nom, description, pastille « webcam + jeu » pour camsplit, carte active marquée),
  à la place de la liste déroulante.
- **Survol** (souris) ou **focus** (clavier) d'une carte : l'aperçu affiche aussitôt le clip avec ce modèle — montage
  « de survol » dérivé (`setTemplate`) passé à `usePreviewAss` (sous-titres, titre : ASS du serveur, délai réduit
  à 80 ms) et à Preview (mise en page) ; rien n'est enregistré ni ajouté à l'historique. Sortie sans clic : retour au
  modèle en cours. Clic : applique.
- Changer de modèle **garde** l'interrupteur sous-titres et la zone webcam choisie (§5) ; les autres réglages de style
  sont remis à ceux du nouveau modèle (comme aujourd'hui) — annulable par Annuler.
- Preview apprend à dessiner camsplit : `cam_rect` / `game_rect` portés en TS (fixture partagée), `cam_box` et `gx`
  exposés à l'éditeur (`editor_data.video.cam_box`, `Shot.gx`).

## 5. Zone de webcam choisie à la main
- **Montage** : champ `cam_box: list[int] | None` (None = celle de la vidéo ; `[]` = forcer « pas de webcam »). Le
  rendu (`prepare_from`) préfère `montage.cam_box` à `Video.cam_box`. Choisir une zone passe aussi le modèle effectif
  en `camsplit` (override `layout: camsplit`) si ce n'est pas déjà le cas. `gx` du plan conservé, sinon 0,5.
- **Éditeur** : bouton « Zone de la webcam » (StylePanel, section Mise en page) → fenêtre avec une image de la source
  (au temps courant) et un rectangle déplaçable et redimensionnable (poignées, clavier : flèches) pré-rempli avec la
  zone détectée ; boutons Valider, « Pas de webcam », Annuler. Validation : `check_montage` vérifie la zone (dans
  l'image, taille minimale 40 px, comme la route admin).
- Case « Utiliser pour les autres clips de cette vidéo » (cochée par défaut) : enregistre aussi la zone sur la vidéo
  (nouvelle route propriétaire `PUT /me/videos/{id}/cam`, mêmes règles que la route admin) ; les clips déjà rendus ne
  sont pas refaits, les prochains rendus l'utilisent.

## 6. Revenir à la version originale
- Bouton « Version originale » dans l'en-tête de l'éditeur (actif s'il existe un montage enregistré ou des
  modifications), avec confirmation (« Tes retouches de ce clip seront perdues »).
- Action : `PUT montage null` (version courante) → l'éditeur recharge l'état d'origine (historique vidé).
- Si le rendu courant vient d'un montage, le rendu d'origine est relancé : `POST /montage/render` accepte l'absence
  de montage = rendu de la chaîne automatique (analyse si le plan ne couvre pas les bornes, puis rendu).

## 7. Timeline : sélection de bandes, fusion, suppression
- **Sélection** sur une piste : clic = un élément ; Maj+clic = plage ; Ctrl/Cmd+clic = ajout ; clic sur le nom de la
  piste = toute la piste. Une sélection reste sur une seule piste.
- **Barre d'outils** de la timeline : Scinder (tête de lecture), Fusionner, Supprimer (+ touches Suppr/Retour
  arrière) ; boutons désactivés quand l'action ne s'applique pas, avec infobulle.
- **Supprimer** : cadrage → segments retirés (retour au cadrage automatique ; les plans auto ne se suppriment pas) ;
  sous-titres → mots masqués (`hidden`) ; bandeaux, B-roll, musique → éléments retirés ; piste « son » = musique.
- **Fusionner** (≥ 2 éléments contigus ou se touchant) : cadrage → un segment couvrant l'ensemble, réglages du premier
  (plans auto inclus : convertis) ; sous-titres → les mots sélectionnés forment un seul groupe affiché ensemble
  (nouveau `WordEdit.group`, même entier pour le groupe ; le rendu ne coupe pas un groupe) ; bandeaux → un bandeau
  couvrant l'ensemble, texte du premier ; B-roll et musique → non fusionnables (bouton désactivé).
- Toutes ces actions passent par le réducteur (Annuler/Rétablir) et restent valides pour `check_montage`.

## 8. Erreurs et cas limites
- Montage enregistré avant v2 : champs nouveaux absents = comportements d'avant.
- Survol rapide de plusieurs cartes : seule la dernière requête d'ASS compte (requêtes annulées).
- Zone webcam hors image ou trop petite : refusée avec message ; vidéo sans source disponible : bouton désactivé.
- Version originale pendant un rendu en cours : bouton désactivé.
- Fusion de segments non contigus : refusée (bouton désactivé).

## 9. Tests (ciblés)
- Python : `game_rects` et `compose` en `GAME` (taille, bande centrée, fond flou) ; repli `GAME` sans webcam en
  camsplit ; `montage.cam_box` prioritaire dans `prepare_from` ; `check_montage` (zone, `GAME`, groupes de mots) ;
  route `PUT /me/videos/{id}/cam` (propriétaire seulement) ; rendu sans montage (original) ; groupes de mots dans le
  découpage des sous-titres ; fixture `framing.json` (GAME, camsplit).
- Web : `framing.test.ts` (fixture) ; `montage.test.ts` (fusion, suppression multiple, setTemplate garde
  sous-titres/webcam) ; `timeline.test.ts` (sélection plage/piste) ; composants : cartes de modèles (survol → montage
  de survol, clic → setTemplate), interrupteur sous-titres, bouton original (confirmation, PUT null).
- Essai réel par l'utilisateur après déploiement (nouvelle image RunPod : le rendu tourne sur RunPod).

## 10. Livraison
Un plan, une branche (`fix/intention-clip` renommée en `feat/editeur-v2`, qui contient déjà « clippez » et le retrait
d'AllanBusiness), une mise en ligne : déploiement + New Release RunPod.
