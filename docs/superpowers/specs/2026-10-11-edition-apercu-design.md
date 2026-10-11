# Édition directe sur l'aperçu — design

## But

Tout modifier depuis l'aperçu de l'éditeur, sans passer par les onglets : cliquer un élément le sélectionne, on le
glisse, le redimensionne, on édite son texte et on règle son style dans une barre contextuelle posée juste au-dessus
de l'aperçu (sur l'image, elle en cachait trop sur un aperçu étroit). Le titre et la bande
floue du modèle de base se retirent chacun séparément. Les onglets restent pour les réglages avancés.

## Éléments

| Élément | Glisser | Poignées | Double-clic | Barre contextuelle |
|---|---|---|---|---|
| Titre | position libre (x, y) | taille du texte | éditer le texte | police, couleurs texte/cadre, bande floue, masquer, centrer |
| Sous-titres | position libre (x, y) | taille du texte | éditer la phrase affichée | police, couleur, mise en valeur, masquer, centrer |
| Bandeau ajouté | position libre (x si pas pleine largeur, y) | taille du texte | éditer le texte | police, couleurs, pleine largeur, supprimer |
| Webcam (camsplit) | — | limite webcam / jeu (hauteur) | — | changer la webcam |
| Image (cadrage) | déplacer l'image dans le cadre | molette : zoom | ouvrir le recadrage | mise en page, recadrer |

Aimantation au centre horizontal (et guide affiché), éléments gardés dans l'image. Un glisser = une annulation.
Éléments masqués : puces « + Titre », « + Sous-titres » et « + Texte » au-dessus de l'aperçu.

## Modèle (réglages du modèle de style, `style.overrides`)

- `x` (nouveau, défaut 540) : centre horizontal des sous-titres ; `y` existant.
- `title_bar.x` (nouveau, défaut centré) ; `title_bar.margin_v` existant (haut du texte) ; `title_bar.size`.
- `title_bar.avoid_faces` : interrupteur « Bande floue » (faux : jamais de bande réservée, le titre reste sur l'image).
  Un titre glissé verticalement quitte la bande (`avoid_faces` faux). En webcam + jeu, sa hauteur se règle par
  `camsplit.title_gap` (écart au haut de la zone jeu) : les montages existants ne changent pas.
- Bandeaux : `x` (nouveau, absent : centré) ; `y`, `size` existants.

## Rendu et aperçu

- L'ASS place chaque élément par `\pos` et le nomme (champ Name : `title`, `sub`, `band<i>`, `hook`), sans changer
  le rendu actuel quand rien n'est déplacé.
- La route d'aperçu renvoie aussi le contour de chaque élément (mesuré avec les polices du rendu) : titre, bandeaux
  (avec leurs temps), sous-titres (centre et taille de chaque groupe, avec ses temps).
- Pendant un glisser, l'aperçu décale lui-même les `\pos` de l'élément dans l'ASS (mouvement immédiat) ; au lâcher,
  le montage est modifié et l'ASS recalculé par le serveur remplace la version locale.

## Tests

Moteur : positions par défaut inchangées, x des sous-titres / titre / bandeaux, bande floue coupée, contours.
Interface : géométrie (aimantation, bornes), décalage de l'ASS, sélection et glisser du calque (vitest).

## Gestes et clavier

Deux doigts : zoom de l'image ou taille d'un texte. Au clavier (aperçu focalisé) : Entrée sélectionne, Tab passe à
l'élément suivant, flèches (Maj : ×10) déplacent, Suppr retire, Échap désélectionne ; la sélection est annoncée
(région `aria-live`). L'agencement large de l'éditeur dépend de sa largeur réelle (≥ 760 px), pas de la fenêtre.
