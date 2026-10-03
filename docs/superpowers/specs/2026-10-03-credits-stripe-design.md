# D3 — Crédits, abonnements Stripe et ajout de vidéo depuis le site — conception

Date : 2026-10-03 · Branche : `feat/credits-stripe` (tirée de `develop` après la fusion de D1)

## 1. Intention

Rendre Clipy payant et utilisable en autonomie : un compte s'abonne (Stripe), reçoit ses crédits, en achète d'autres
(packs), ajoute une vidéo depuis le site (lien ou fichier, plage facultative) et retrouve ses clips. Chaque action est
tracée avec son coût réel, y compris pour les comptes sans limite de la bêta.

Décisions de l'utilisateur (modèle économique, voir aussi la mémoire du projet) :
- formules mensuelles nettes (pas de TVA, art. 293 B du CGI) : Découverte 9 € / 120 crédits, Clippeur 29 € / 600,
  Pro 79 € / 2 000 ; 1 crédit = 1 minute (commencée) de la plage de vidéo traitée ; retouches de l'éditeur gratuites ;
- crédits du mois remis à zéro à chaque date anniversaire de l'abonnement (non reportés) ;
- packs 100 crédits 4,99 €, 500 crédits 18,99 €, 1 500 crédits 54,99 € : **achat réservé aux abonnés actifs**, crédits
  **jamais remis à zéro, jamais gelés, utilisables même sans abonnement en cours** ; on consomme d'abord les crédits du
  mois, puis ceux des packs ;
- pas d'essai gratuit ; une inscription donne 0 crédit ;
- **réservation des crédits à l'ajout**, remboursement si le traitement échoue avant la sélection des moments ou si la
  vidéo est un doublon d'une vidéo du même compte ;
- **plage facultative** à l'ajout ; **aucune limite de durée** (le pipeline gère toute longueur) hormis le solde ;
- **plus de plafond de clips** : tous les moments au-dessus du seuil de qualité sont gardés (la détection par la piste
  audio viendra dans un chantier ultérieur) ;
- changement de formule : passage à une formule supérieure immédiat au prorata, passage à une formule inférieure à la
  fin de la période ; résiliation à la fin de la période ;
- comptes sans limite (l'utilisateur, testeurs de la bêta) : aucun débit, mais **tout est tracé** (ce qu'ils ont fait,
  ce qu'ils auraient payé, ce qu'ils ont coûté).

Critères de réussite :
1. Un compte s'abonne par Stripe Checkout (mode test), reçoit ses crédits au webhook, achète un pack, gère son
   abonnement dans le portail Stripe.
2. Il ajoute une vidéo par lien ou par fichier, choisit une plage, voit le coût, confirme ; les crédits sont réservés,
   la vidéo traverse le pipeline, les clips apparaissent ; un échec ou un doublon rembourse.
3. Deux ajouts simultanés ne dépassent jamais le solde ; un événement Stripe reçu deux fois n'a d'effet qu'une fois.
4. Renouvellement, passage à une formule supérieure ou inférieure, résiliation et paiement refusé sont gérés.
5. `clip usage` montre pour chaque compte et chaque vidéo : minutes, crédits, clips, temps GPU, coût du cerveau, coût
   total.

Hors périmètre : détection audio des moments, RunPod (D2), production et pages légales/CGV (D4), envoi direct des
fichiers vers R2, factures en mode réel.

## 2. Données

Nouvelles tables (migration Alembic) :

- `credit_entry` — registre **en ajout seul** (jamais modifié ni supprimé) :
  `id`, `user_id`, `delta` (entier, + ou −), `pool` (`monthly` | `pack` | `none`), `kind` (`grant_monthly`,
  `expire_monthly`, `grant_pack`, `reserve`, `refund`, `adjust`, `usage_unlimited`), `video_id` (nullable),
  `stripe_ref` (nullable, **unique** quand présent : identifiant de facture, de session Checkout…), `note`, `created_at`.
- `credit_balance` — compteur par compte, tenu à jour dans la même transaction que le registre, verrouillé
  (`SELECT … FOR UPDATE`) : `user_id` (clé), `monthly`, `pack`. Invariant : égal à la somme du registre par pool
  (vérifié par un test et par `clip credits check`).
- `subscription` — un par compte : `user_id` (unique), `stripe_customer_id`, `stripe_subscription_id`, `plan`
  (`decouverte` | `clippeur` | `pro`), `status` (`active` | `past_due` | `canceled`), `current_period_end`,
  `pending_plan` (passage à une formule inférieure prévu, nullable), `updated_at`.
- `stripe_event` — identifiants des événements déjà traités : `id` (clé = identifiant Stripe), `type`, `received_at`.
- `usage_cost` — une ligne par tâche terminée : `task_id`, `user_id` (nullable), `video_id`, `clip_id` (nullable),
  `kind` (étape), `duration_ms`, `worker` (`local` en attendant D2), `gpu_eur`, `brain_model`, `brain_input_tokens`,
  `brain_output_tokens`, `brain_eur`, `created_at`.
- `app_user.unlimited` (booléen, défaut faux).
- `video` : `range_start_s`, `range_end_s` (nullable : vidéo entière), `credits_reserved` (entier) ;
  **empreinte `sha256` unique par compte** (`UNIQUE (owner_id, sha256)`) au lieu d'unique pour tout le site.

## 3. Crédits (`clipfactory/credits.py`)

- `minutes_for(duration_s) = ceil(duration_s / 60)` (minimum 1).
- `reserve(s, user, video, minutes)` : verrouille le solde ; compte sans limite → une ligne `usage_unlimited` (pool
  `none`, `delta = -minutes`, sans effet sur le solde) ; sinon prend d'abord `monthly` puis `pack` (une ligne `reserve`
  par pool touché), ou lève `InsufficientCredits(needed, available)`.
- `refund(s, video, reason)` : rend à chaque pool ce que les lignes `reserve` de la vidéo en ont pris, une seule fois
  par vidéo ; la part `monthly` n'est pas rendue si une remise à zéro (`expire_monthly`) a eu lieu depuis la
  réservation (elle aurait expiré) ; la part `pack` l'est toujours.
- `renew(s, user, plan_credits, stripe_ref)` : `expire_monthly` du reliquat du mois puis `grant_monthly` du quota.
- `upgrade(s, user, old_credits, new_credits, stripe_ref)` : `grant_monthly` de la différence, au prorata du temps
  restant de la période (voir §10).
- `grant_pack(s, user, credits, stripe_ref)`.
- Toute opération portant une `stripe_ref` déjà présente est ignorée (idempotence).
- Remboursement automatique : quand l'ingestion, la transcription ou la sélection des moments échoue définitivement
  (`on_final_failure`, voir §10), ou quand la vidéo est un doublon d'une vidéo du même compte. Une sélection réussie
  n'est jamais remboursée, même avec peu de clips ou aucun.

## 4. Stripe (`clipfactory/billing.py`, routes `clipfactory/api/billing.py`)

- Prix retrouvés par **clé de recherche** : `plan_decouverte`, `plan_clippeur`, `plan_pro`, `pack_100`, `pack_500`,
  `pack_1500` ; quotas et crédits lus dans la métadonnée `credits` de chaque prix (une seule source de vérité),
  gardés en cache mémoire 10 minutes.
- `POST /billing/checkout {plan | pack}` (compte connecté, origine vérifiée) : session Checkout (abonnement ou paiement
  unique), client Stripe créé à la première fois (`metadata.user_id`) ; abonné qui redemande une formule → 409 (le
  site l'envoie au portail) ; pack sans abonnement actif → 403.
- `POST /billing/portal` : lien du portail client (moyen de paiement, factures, résiliation à la fin de la période,
  changement de formule).
- `GET /billing` : formule, statut, renouvellement, soldes, historique paginé du registre.
- `POST /billing/webhook` : signature vérifiée (`CF_STRIPE_WEBHOOK_SECRET`), événement ignoré s'il est déjà dans
  `stripe_event` ; traitement et enregistrement dans la même transaction :

| Événement | Effet |
|---|---|
| `checkout.session.completed` (paiement unique) | `grant_pack` (référence : identifiant de session) |
| `invoice.paid` (création ou renouvellement) | `renew` (référence : identifiant de facture) ; `subscription` à jour |
| `customer.subscription.updated` | plan, statut, fin de période, `pending_plan` ; passage à une formule supérieure : `upgrade` |
| `customer.subscription.deleted` | statut `canceled` (les packs restent utilisables) |
| `invoice.payment_failed` | statut `past_due` (pas de nouveaux crédits du mois) |

- Portail Stripe réglé (documentation) : passage à une formule supérieure immédiat au prorata, passage à une formule
  inférieure à la fin de la période, résiliation à la fin de la période.
- Crédits **jamais** accordés au retour de Checkout : la page « Merci » interroge `GET /billing` jusqu'à l'arrivée du
  webhook (délai d'attente affiché au bout de 30 s).
- Réglages : `CF_STRIPE_SECRET_KEY`, `CF_STRIPE_WEBHOOK_SECRET` (dans `.env`, remplis par l'utilisateur),
  `CF_SITE_URL` (adresses de retour de Checkout).
- Compose : service `stripe-cli` (profil `tools`) qui relaie les webhooks du mode test vers `api:8000/billing/webhook`.
- Produits et prix : créés en mode test (connecteur Stripe ou tableau de bord) avec clés de recherche et métadonnée
  `credits` ; pied de facture « TVA non applicable, art. 293 B du CGI ».

## 5. Ajout de vidéo

Routes (compte connecté) :
- `POST /me/videos/probe {url}` : yt-dlp sans téléchargement → titre, chaîne, durée, vignette ; lien invalide, privé
  ou non pris en charge → 422 avec un message clair.
- `PUT /me/uploads` : envoi du fichier (mp4, mov, mkv, webm ; 4 Go maximum en bêta) vers la clé
  `uploads/<compte>/<id>.<ext>` ; durée lue par ffprobe (lien signé interne) ; fichier illisible → 415 et
  suppression ; envois non utilisés supprimés après 24 h par le nettoyage.
- `POST /me/videos {url | upload_id, profile, start_s?, end_s?}` : plage validée (0 ≤ début < fin ≤ durée, au moins
  10 s) ; minutes = `minutes_for(fin − début)` ; **réservation et création de la vidéo dans la même transaction** ;
  ingestion mise en file. Même URL (normalisée) déjà ajoutée par ce compte et non échouée → renvoie la vidéo
  existante sans débit. Plus de 3 vidéos en traitement pour ce compte → 429 « Attends la fin d'un traitement » (pas
  pour un compte sans limite). Solde insuffisant → 402 avec besoin et solde.
- La route admin `POST /videos` et `data/inbox` (ligne de commande) restent pour l'administrateur.

Pipeline :
- Ingestion : lien → téléchargement de la plage seule (sections yt-dlp) ; fichier envoyé → découpe de la plage
  (ffmpeg, copie des flux) ; sans plage → vidéo entière. La suite du pipeline travaille sur cet extrait.
- Doublon : seulement parmi les vidéos du **même compte** → `duplicate` et remboursement.
- Échec définitif de l'ingestion ou de la transcription → remboursement.
- Sélection : `max_clips` retiré des profils et de la configuration ; tous les moments au-dessus du seuil de qualité
  du profil sont gardés ; la consigne du cerveau (`prompts/select`, nouvelle version) demande tous les moments qui
  tiennent seuls.

## 6. Suivi des coûts

- À la fin de chaque tâche (worker), une ligne `usage_cost` : durée, coût GPU estimé (`duration × CF_GPU_EUR_PER_HOUR`,
  défaut 0,64 €/h ≈ L4 RunPod, remplacé par le coût réel en D2), et pour les étapes du cerveau, modèle, jetons et coût
  (tarifs par modèle dans `config/costs.yaml`).
- `clip usage <email> [--depuis AAAA-MM-JJ]` : par vidéo, minutes, crédits réservés/remboursés, clips obtenus, temps
  GPU, coût du cerveau, coût total ; totaux. `clip usage --tous` : par compte.
- `clip unlimited <email> [--off]` ; `clip credits <email> [--ajuster N --note "…"]` (ligne `adjust`) ;
  `clip credits check` (soldes = somme du registre).

## 7. Site

FR et EN, responsive, contrastes vérifiés (matrice e2e et Lighthouse) :
- **Paramètres → Facturation** : formule, statut, renouvellement ; soldes du mois et des packs ; « Choisir une
  formule », « Acheter des crédits » (abonnés), « Gérer l'abonnement » (portail) ; historique paginé.
- **Formules** (page publique) : boutons « S'abonner » → connexion/inscription si besoin, puis Checkout.
- **Barre latérale** : solde toujours visible, lien vers la facturation.
- **« Ajouter une vidéo »** (tableau de bord, « Mes clips ») : fenêtre en trois étapes — source (lien ou fichier, barre
  de progression de l'envoi), aperçu (titre, durée, plage hh:mm:ss, profil deviné : Twitch pour twitch.tv), confirmation
  (coût, solde après ; bouton désactivé et liens vers formules/packs si le solde manque).
- **Page « Merci »** après Checkout : attend la confirmation du paiement.

## 8. Tests

- Registre : mois puis packs, refus si solde insuffisant, remboursement par pool (avec et sans remise à zéro
  intermédiaire), renouvellement, passage à une formule supérieure, compte sans limite tracé sans débit, deux
  réservations simultanées (deux sessions) qui ne dépassent jamais le solde, `clip credits check`.
- Webhooks : événements signés simulés, signature invalide → 400, événement rejoué sans effet, chaque ligne du tableau
  du §4.
- Checkout/portail : appels Stripe simulés (pas de réseau), refus abonné/pack sans abonnement.
- Ajout : probe (yt-dlp simulé), envoi et durée, plage, 402, 429, doublon du même compte remboursé, doublon d'un autre
  compte accepté, échec d'ingestion remboursé, téléchargement d'une plage.
- Coûts : lignes `usage_cost` par étape, `clip usage`.
- Site : tests unitaires ; e2e de l'ajout de vidéo, de la page facturation et du parcours Checkout jusqu'au webhook
  (Stripe CLI, mode test) ; matrice et Lighthouse.
- Manuel avec l'utilisateur : vrai paiement en mode test (carte 4242), pack, portail, résiliation.

## 9. Écarts assumés

- Envoi de fichier en parties (`POST /me/uploads`, `PUT /me/uploads/{id}/parts/{n}`, `POST …/complete`) au lieu d'un
  seul `PUT` : le relais `/backend` de Next.js garde chaque corps en mémoire et le tronque au-delà de 210 Mo.
- Page « Merci » : elle interroge `GET /billing/checkout-status?session_id=…` (le webhook de cette session a-t-il
  crédité le compte ?) plutôt que `GET /billing`.
- `subscription` : colonne `cancel_at_period_end` en plus ; `plan` et `status` nuls tant que le client Stripe existe sans
  abonnement.
- Coût GPU compté pour les seules étapes du worker GPU ; les étapes io ont une ligne `usage_cost` avec `gpu_eur = 0`.
- Administration par des routes `/admin/…` ; `DELETE /admin/videos/{id}` ajoutée.
- Tarifs publics : montants affichés dans `config/landing.yaml`, facturation et crédits issus des prix Stripe.
- Doublon d'un lien : même lien et même plage, vidéo existante sans débit ; autre plage, nouvelle vidéo.
- Résiliation : à `customer.subscription.deleted`, le reliquat du mois expire (`expire_monthly`) ; les packs restent.
- Suppression d'un compte : l'abonnement en cours est d'abord résilié chez Stripe.
- Liens : extracteur générique de yt-dlp interdit, un site non pris en charge donne 422.

## 10. Écarts constatés

Relecture finale (avant l'essai manuel en mode test, qui n'a pas encore eu lieu) :

- **Formule supérieure au prorata** (remplace `upgrade` du §3). Accorder toute la différence de quota pour une
  facture au prorata permettait de passer à Pro la veille du renouvellement (≈ 2 € pour 1 880 crédits), puis de
  programmer le retour. `upgrade` accorde maintenant `ceil(différence × temps restant / durée de la période)`, le
  temps restant étant compté à la date de l'événement Stripe (`created`) et la période lue dans l'élément de
  l'abonnement (`current_period_start`, `current_period_end`). Sans ces dates, ou si l'événement tombe hors de la
  période, toute la différence est accordée. À vérifier pendant l'essai manuel avec une horloge de test (date des
  événements sous horloge).
- **Packs : tous les moyens de paiement actifs dans Stripe** (corrigé à l'essai manuel : Stripe refuse désormais
  `payment_method_types`, les moyens se règlent dans le tableau de bord). Un paiement différé (prélèvement SEPA…)
  finit la session `unpaid` ; le pack est crédité à `checkout.session.async_payment_succeeded`, une seule fois (même
  référence que la session).
- **Échec définitif de la sélection remboursé** (précise le §3). Une panne de la sélection des moments (cerveau en
  erreur répétée) rend les crédits, comme l'ingestion et la transcription ; une sélection réussie mais pauvre
  (`no_clips`, peu de clips) ne l'est toujours pas.
