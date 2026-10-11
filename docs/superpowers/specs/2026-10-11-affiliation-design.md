# Affiliation — design

## But

Des créateurs partenaires amènent des clients payants à Clipy et touchent une commission. L'administrateur seul crée
les affiliés. Les clients sont attribués automatiquement (lien ou code promo) ou à la main ; les commissions sont
payées automatiquement (virement Stripe Connect) ou à la main (virement de l'administrateur, marqué « payé »).

## Règles

- **Commission** : `rate` % (25 par défaut) de chaque paiement encaissé du client (abonnements et packs : toute
  facture payée), pendant `months` mois (12 par défaut, vide = à vie) à partir de son premier paiement commissionné.
- **Réduction client** : chaque affilié a un code promo Stripe (`code`, par défaut le slug en majuscules) :
  `discount_percent` % (20 par défaut) pendant `discount_months` mois (1 par défaut), premier achat seulement
  (`first_time_transaction`). Le client venu par le lien reçoit la réduction d'office à son premier abonnement ; les
  autres peuvent saisir un code au paiement (`allow_promotion_codes`).
- **Attribution**, de la plus forte à la plus faible :
  1. manuelle (`clip affilie rattacher`), qui écrase tout ;
  2. lien `?ref=<slug>` : cookie `clipy_ref` de 60 jours (dernier lien cliqué), lu à l'inscription (e-mail ou Google) ;
  3. code promo d'un affilié utilisé au Checkout, si le client n'est pas déjà rattaché.
  Un client rattaché le reste (sauf changement manuel). Un affilié ne peut pas être rattaché à lui-même. Un affilié
  en pause ne gagne plus de commission ni de nouveaux clients.
- **Délai de garantie** : une commission devient payable 30 jours après le paiement (fenêtre de remboursement).
- **Remboursement** : la commission est recalculée sur le montant non remboursé ; si elle était déjà payée, une
  commission négative de la différence est déduite du prochain versement.
- **Versement** : tout ce qui est payable (somme ≥ 0). Automatique chaque jour (service `backup`) pour les affiliés en
  mode `auto` dont le compte Stripe Connect accepte les virements, si le dû atteint 50 € ; sinon versement manuel.

## Stripe Connect

Compte connecté « complet » (tableau de bord Stripe de l'affilié, risque géré par Stripe : `controller` avec
`stripe_dashboard.type=full`, `losses.payments=stripe`, `fees.payer=account`, capacités `card_payments` et
`transfers`), ouvert par un lien d'inscription Stripe (`AccountLink`) depuis la page « Affiliation ». Les comptes
Express exigeraient que la plateforme porte le risque de pertes (réglage du tableau de bord Stripe) : non retenu.
Virement : `Transfer` en EUR depuis le solde de Clipy, idempotent (clé tirée des commissions versées). Échec (solde
insuffisant, compte restreint) : versement annulé, commissions restent payables, alerte à l'administrateur.

## Données

- `affiliate` : user_id (unique), slug (unique), code, stripe_coupon_id, stripe_promotion_code_id, rate,
  months, discount_percent, discount_months, payout_mode (`auto` | `manual`), stripe_account_id, status
  (`active` | `paused`), note, created_at.
- `referral` : user_id (unique), affiliate_id, source (`link` | `code` | `manual`), commission_until, created_at.
- `commission` : affiliate_id, referral_user_id, stripe_invoice_id, kind (`sale` | `refund`), base_cents,
  amount_cents, available_at, payout_id, void, created_at ; unique (stripe_invoice_id, kind, …) pour l'effet unique.
- `payout` : affiliate_id, mode, amount_cents, stripe_transfer_id, reference, status (`paid` | `failed`), created_at.
- `affiliate_click` : affiliate_id, day, count (unique affiliate_id + day). Aucune IP.

## Points d'entrée

- Webhooks : `invoice.paid` → commission ; `checkout.session.completed` → attribution par code (puis commission de
  la facture de la session, si `invoice.paid` est arrivé avant) ; `charge.refunded` → ajustement.
- API compte : `GET /affiliate` (404 si pas affilié), `POST /affiliate/connect` (lien d'inscription Stripe),
  `POST /affiliate/click` (appelé par le proxy du site, sans session).
- Admin (CLI `clip affilie …`) : `creer`, `liste`, `voir`, `modifier`, `rattacher`, `detacher`, `payer`
  (manuel, avec référence) et `payer --auto`.
- Site : `?ref=` sur n'importe quelle page pose le cookie et compte le clic ; page `/app/affiliation` visible des
  seuls affiliés.

## Tests

Unitaires (faux Stripe) : attribution (lien, code, manuel, priorités, auto-parrainage), commission (taux, durée,
effet unique, pause), garantie de 30 jours, remboursement avant et après versement, versement manuel et automatique
(succès, seuil, échec), API, CLI. Le proxy : test vitest du cookie.
