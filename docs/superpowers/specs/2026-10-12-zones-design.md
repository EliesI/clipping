# Zones et incrustations — design

Décidé avec l'utilisateur le 2026-10-12 : « tout doit être modulable et réglable », directement dans l'éditeur, sans
rien prévoir à l'avance.

## But

Chaque mise en page (plein cadre, écran partagé, image entière 16:9, jeu sur fond flou, webcam + jeu) devient un
ensemble de **zones** visibles et réglables sur l'aperçu : on les déplace, les redimensionne, on redécoupe ce qu'elles
montrent de la vidéo d'origine, on les supprime. Par-dessus, des **incrustations** (alerte de don, chat, compteur…)
découpées dans la vidéo d'origine, placées librement et visibles pendant une durée choisie (10 s, tout le clip…).

## Notions

- **Zone** : un rectangle source (dans la vidéo d'origine) affiché dans un rectangle de sortie (1080 × 1920).
  Le rectangle source est recadré au format de la sortie (recadrage centré, jamais d'étirement).
- **Rôle** d'une zone de mise en page : `main` (plein cadre), `p0` / `p1` (écran partagé, haut / bas), `image`
  (image entière), `game` (jeu sur fond flou, ou jeu du format webcam + jeu), `cam` (webcam).
- **Source automatique** : tant qu'on ne la redécoupe pas, la source d'une zone de mise en page suit l'analyse
  (visages, action, personne suivie), recalculée au format de sa destination. Redécoupée à la main, elle devient
  fixe ; « Suivi automatique » la remet en automatique.
- **Fond** : ce qui est visible hors des zones — l'image floutée (`blur`, défaut) ou du noir (`black`).

## Modèle (montage)

```
ZoneSlot      { role: "main"|"p0"|"p1"|"image"|"game"|"cam",
                dst: [x, y, w, h] px de sortie (entiers, w et h ≥ 16, dans 1080×1920),
                src: [x, y, w, h] normalisés (0–1) | null (automatique) }
FramingSegment.zones: ZoneSlot[] | null      (au plus 6 ; null = mise en page automatique, rendu inchangé)
FramingSegment.background: "blur" | "black" | null
Overlay (span start/end, temps source) { src: [x, y, w, h] normalisés (obligatoire), dst: [x, y, w, h] px }
Montage.overlays: Overlay[]                  (au plus 20 ; ordre = empilement, la dernière devant)
```

Les zones d'un segment s'appliquent à chaque image du segment (comme les autres retouches de cadrage) ; l'ordre de la
liste est l'empilement (la dernière devant). Dans le format webcam + jeu (toute la vidéo), les segments servent aussi :
les rôles `cam` et `game` y remplacent la mise en page fixe.

## Rendu (moteur et aperçu identiques)

1. `placements(image)` : liste `(rôle, source px, destination px, netteté)` et fond, calculée par mise en page
   exactement comme aujourd'hui (le rendu sans zones est identique au pixel près, testé) :
   - plein cadre : `main` = cadre unique sur toute la zone utile (sous le bandeau titre s'il y en a un) ;
   - écran partagé : `p0`, `p1` = moitiés haute et basse ;
   - image entière : `image` sur fond flou ; jeu sur fond flou : `game` sur fond flou ;
   - webcam + jeu : `cam` (netteté) en haut, `game` en dessous.
2. Zones du segment : chaque zone prend sa destination ; sa source est fixe, ou automatique (recalculée au format de
   la destination : cadre unique, panneau d'écran partagé, webcam, jeu, sinon recadrage centré de la source de base).
   Un rôle absent de la mise en page de l'image retombe sur le cadre unique.
3. Peinture : fond (flou de toute l'image sur la zone utile, ou noir ; bandeau titre en haut s'il y en a un), puis
   zones dans l'ordre.
4. Incrustations actives à l'instant (temps source) : collées par-dessus, après le B-roll, avant les sous-titres.

## Éditeur

- **Aperçu** : chaque zone de l'image affichée est sélectionnable. Glisser = déplacer, poignées = redimensionner
  (aimantation aux bords et au centre), double-clic = redécouper la source. La première retouche fige les zones du
  segment courant (plan automatique ou segment de cadrage) puis applique la modification.
- **Limite entre deux zones empilées** (écran partagé, webcam + jeu) : glisser la limite règle les deux à la fois
  (50/50 → 60/40).
- **Barre contextuelle d'une zone** : redécouper, suivi automatique, devant / derrière, supprimer, fond flou / noir,
  « Mise en page d'origine » (efface les zones du segment).
- **Sélecteur de source** : l'image d'origine en grand, rectangle au format de la destination, déplaçable et
  redimensionnable ; pour une incrustation, rectangle libre.
- **« + Zone »** (puce au-dessus de l'aperçu) : on trace un rectangle dans l'image d'origine ; l'incrustation est
  posée au centre de l'aperçu, de la tête de lecture à +10 s (dans les bornes du clip), puis se déplace, se
  redimensionne et se redécoupe comme une zone.
- **Timeline** : piste « Incrustations », un bloc par incrustation (déplacer, étirer, couper, supprimer) ; réglages
  dans l'inspecteur (début, fin).

## Fondus, logo, netteté (ajoutés le 2026-10-12)

- `Overlay.fade` (0 à 3 s) : fondu linéaire d'entrée et de sortie (borné à la moitié de la durée).
- `Overlay.asset` : incrustation d'une image importée (logo, PNG transparent respecté) au lieu de la vidéo ; `src`
  rogne l'image. Puce « + Logo » : image en haut à droite, sur tout le clip.
- Aperçu : netteté de la zone webcam simulée (filtre de netteté du navigateur), comme au rendu.

## Hors périmètre (plus tard)

Bords arrondis, ombres.

## Tests

Moteur : rendu sans zones identique à l'ancien (toutes les mises en page, avec et sans bandeau), zones déplacées et
redimensionnées, source fixe et automatique, fond noir, incrustations dans leur plage de temps, validation du modèle.
Site : placements identiques au moteur (cas partagés), gestes du calque (déplacer, redimensionner, limite), sélecteur,
piste de la timeline. Parcours navigateur : zones et incrustation posées, rendu final vérifié sur le staging.
