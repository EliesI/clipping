# Formules en heures de rediff et en clips — design

Remplace le modèle « crédits » (1 clip = 6 crédits, heures de pré-analyse incluses puis 1 crédit / 2 min).
Décidé avec l'utilisateur le 2026-10-12.

## But

Une offre lisible pour celui qui paie (« 10 h de rediff et 70 clips par mois »), un seul débit par action, et aucune
perte possible : l'analyse et les clips sont plafonnés chacun par un solde.

## Offre

| Formule | Prix | Analyse | Clips | Marge au pire (coûts moyens) |
|---|---|---|---|---|
| Découverte | 10 €/mois | 4 h (240 min) | 30 | 52 % (offre d'appel, aucun bridage) |
| Clippeur | 29 €/mois | 10 h (600 min) | 70 | 60 % |
| Pro | 59 €/mois | 20 h (1 200 min) | 145 | 60 % |

Packs (réservés aux abonnés actifs, jamais perdus) : **+20 clips à 9,99 €**, **+5 h de rediff à 5,99 €**.
Marges calculées sur les coûts de production seuls (0,44 €/h analysée, 0,10 €/clip, sécurité de 10 % comprise).

## Règles de débit

- Deux soldes par compte : **clips** et **minutes d'analyse**, chacun en deux réserves : `monthly` (accordée à chaque
  renouvellement, remise à zéro) et `pack` (jamais remise à zéro). On consomme le mois, puis les packs.
- **Vidéo longue** (au-delà de la durée maximale d'un clip) : à l'ajout, débit des minutes commencées de la plage
  analysée. Remboursées si la recherche échoue ou ne trouve aucun moment.
- **Choix des moments** : 1 clip par moment choisi, débité au choix. Remboursé si le clip échoue avant la sélection.
- **Vidéo courte** (traitée directement) : 1 clip, aucune minute.
- Comptes sans limite (`unlimited`) : rien n'est débité, tout est tracé (réserve `none`), par unité.
- Éditeur : **10 nouveaux rendus au plus par clip** (`Clip.render_count`, erreur 409 `render_limit`), le rendu
  automatique initial n'est pas compté ; le rerendu d'administration non plus.
- Plus d'heures de pré-analyse incluses ni de dépassement : `pricing.py` ne garde que les constantes utiles.

## Données

- `credit_entry.unit` (`clips` | `minutes`, défaut `clips`) ; `stripe_ref` reste unique : les octrois d'un même
  événement Stripe portent un suffixe `:clips` / `:minutes`.
- `credit_balance` : `monthly`, `pack` (clips) + `minutes_monthly`, `minutes_pack`.
- `video.minutes_reserved` (minutes débitées à l'ajout) à côté de `credits_reserved` (clips) ; `preanalysis_credits`
  n'est plus écrit. L'ingestion ne lit plus `credits_reserved` comme des minutes payées : elle s'appuie sur la plage.
- `clip.render_count` (rendus demandés depuis l'éditeur).
- Migration des soldes existants : crédits de pack C → `ceil(C / 6)` clips et 8 minutes d'analyse par clip
  converti ; les entrées existantes deviennent des `clips`. Les crédits du mois (aucun en prod) sont remis à zéro.

## Stripe

- Clés de recherche : `plan_decouverte`, `plan_clippeur`, `plan_pro`, `pack_clips_20`, `pack_hours_5` ; métadonnées
  `clips` et `minutes` (seule source de vérité des quantités) et `plan` (clé de la formule, pour retrouver la formule
  d'un ancien prix sans clé de recherche).
- Script `clip stripe catalogue` : crée les prix manquants (montants changés : Découverte 10 €, Pro 59 €, les deux
  packs), transfère les clés de recherche, met à jour les métadonnées, désactive les anciens packs. Idempotent, lancé
  en test (local) puis en réel (prod).
- Abonnés en cours : gardent leur prix (aucune hausse imposée) et reçoivent les nouveaux quotas au renouvellement
  (la formule est lue par la clé de recherche, sinon par `metadata.plan`).
- Passage à une formule supérieure : différence de clips et de minutes au prorata, comme avant.

## Site

- Tarifs, abonnement, tableau de bord et barre latérale : deux compteurs (« 6 h 40 de rediff · 52 clips »).
- Ajout de vidéo : « Analyse : 2 h (120 min) — il te restera 4 h 10 ». Vidéo courte : « 1 clip ».
- Choix des moments : « 8 clips — il t'en restera 22 ». Historique : quantité avec son unité.
- Éditeur : message clair à la limite des rendus.
- CGV mises à jour (version légale changée : nouvelle acceptation), e-mails (bienvenue, moments prêts, solde bas),
  aide/FAQ, notes de version 0.1.15.

## Suivi de la marge

`clip marge [--jours 30]` : pour chaque formule, chiffre d'affaires des abonnés et coût de production réel
(usage_cost) sur la période, marge réelle ; à lancer chaque mois.

## Tests

Unité : réservation/remboursement par unité, renouvellement et passage supérieur (deux unités), packs, migration des
soldes, catalogue Stripe (faux client), limite de rendus. Site : compteurs, devis, choix des moments, tarifs.
