# D4 — Mise en ligne (prod sur le VPS Hostinger, clipy.fr) — conception

Date : 2026-10-03 · Branche : `feat/mise-en-ligne` (tirée de `develop` après D1 et D3)

## 1. Intention

Mettre Clipy en ligne sur `https://clipy.fr`, sur le VPS Hostinger existant, **configuré comme la production** dès le
départ : un inconnu peut s'inscrire, confirmer son e-mail, payer, ajouter une vidéo et récupérer ses clips ; les
e-mails partent ; les pages légales sont en ligne ; la base est sauvegardée ; une mise à jour se déploie en une
commande et se défait aussi vite.

Décisions de l'utilisateur :
- environnements : **local** (PC, RustFS, Stripe test) et **prod** (le VPS) ; une staging viendra quand il y aura des
  utilisateurs (rien dans le code ne l'empêche : tout passe par la configuration) ;
- déploiement : **Docker Compose + Caddy (HTTPS automatique) + images construites par GitHub Actions** et publiées sur
  le registre GitHub (GHCR) ; le VPS ne compile rien ;
- e-mails Brevo ; **confirmation d'adresse obligatoire** avant de payer ou d'ajouter une vidéo ;
- pages légales (mentions légales, CGV/CGU, confidentialité) à partir de la fiche société.com de la micro-entreprise
  (https://www.societe.com/societe/monsieur-elies-hariate-102574902.html) ; renonciation au droit de rétractation à la
  case du paiement ; pas de bandeau cookies (cookies indispensables seulement, pas de statistiques) ;
- inscription ouverte ; Stripe en mode réel dès l'activation du compte (clés de test d'ici là, sans changement de
  code) ; bucket R2 `clipy-prod` avec sa propre clé.

Critères de réussite :
1. `https://clipy.fr` (et `www` redirigé) répond en HTTPS avec un certificat valide ; l'API est servie sous le même
   domaine.
2. Parcours complet en prod : inscription → e-mail de confirmation → paiement (test puis réel) → ajout de vidéo →
   clips → téléchargement.
3. Mot de passe oublié fonctionnel ; e-mails « clips prêts » et « crédits bas » envoyés dans la langue du compte.
4. Pages légales FR/EN liées dans le pied de page ; case de renonciation au paiement.
5. Sauvegarde nocturne de la base vers R2, restauration testée et documentée.
6. `deploy.sh` met à jour la prod (migrations comprises) en une commande ; retour à la version précédente par
   étiquette d'image ; alertes si le site tombe.

Hors périmètre : calcul GPU distant (D2 : en attendant, le worker GPU tourne sur le PC de l'utilisateur, branché selon
la solution retenue en D2), staging, statistiques d'audience, campagnes (C).

## 2. Configuration par environnement

- `CF_ENV` = `local` | `prod` (plus tard `staging`) : seuls effets directs — `noindex` hors prod, cookie `Secure`
  obligatoire en prod, refus de démarrer en prod si un secret requis manque (`CF_ADMIN_TOKEN`, clés Stripe, Brevo,
  R2, `CF_SITE_URL`).
- Fichiers : `.env` (local), `.env.prod` sur le VPS uniquement (jamais commité ; modèle `.env.prod.example`).
- `compose.prod.yaml` : images GHCR étiquetées (`ghcr.io/<compte>/clipy-api:<sha>`, `clipy-web:<sha>`), services
  `caddy`, `db`, `api`, `web`, `worker-io`, `backup` ; pas de RustFS (R2), pas de worker GPU (D2), pas de ports publiés
  hors 80/443 (Caddy).

## 3. Déploiement

- **CI (GitHub Actions)** : à chaque PR, tests Python sans GPU, tests du site et types ; à chaque fusion sur `main`,
  construction et publication des images `api` et `web` étiquetées par le SHA du commit et `latest`.
- **`deploy.sh <sha|latest>`** (lancé depuis le PC, par SSH) : récupère les images sur le VPS, lance
  `alembic upgrade head` dans un conteneur à part, redémarre `api`, `web`, `worker-io` ; vérifie `/health` ; en échec,
  affiche la commande de retour (`deploy.sh <sha précédent>`). Le SHA déployé est noté dans `/srv/clipy/DEPLOYED`.
- **Caddy** : `clipy.fr` → `web` ; `/backend/*` relayé par le site comme en local ; `www.clipy.fr` → redirection ;
  certificats Let's Encrypt automatiques ; en-têtes HSTS, `X-Content-Type-Options`, `Referrer-Policy`,
  `Permissions-Policy` ; COOP/COEP de l'éditeur inchangés ; journaux tournés.
- **Serveur** (procédure documentée `docs/deploiement.md`, script `scripts/vps-setup.sh` idempotent) : utilisateur
  dédié, SSH par clé uniquement (mot de passe et root désactivés), pare-feu (22, 80, 443), mises à jour de sécurité
  automatiques, **fail2ban** sur SSH (bannit une IP après 5 échecs en 10 min), Docker, rotation des journaux Docker.
  La base n'est jamais exposée.

## 4. E-mails (Brevo)

- Envoi par l'API transactionnelle Brevo (`CF_BREVO_API_KEY`), expéditeur `Clipy <no-reply@clipy.fr>` ; domaine
  authentifié (SPF, DKIM, DMARC : enregistrements DNS documentés).
- Modèles dans le dépôt (FR et EN, texte + HTML simple), langue du compte :
  - **confirmation d'adresse** (lien signé valable 48 h, renvoi possible) ;
  - **mot de passe oublié** (lien signé valable 1 h, usage unique ; toutes les sessions fermées après changement) ;
  - **clips prêts** (fin de traitement d'une vidéo ; désactivable dans les paramètres) ;
  - **crédits bas** (solde du mois < 10 % du quota, une fois par période).
- Reçus et factures : envoyés par Stripe.
- Compte non confirmé : accès au tableau de bord, mais paiement et ajout de vidéo refusés (403 « Confirme ton adresse
  e-mail ») avec un bandeau et un bouton de renvoi. Les comptes existants sont marqués confirmés par la migration.
- En local et dans les tests : envois écrits dans les journaux (aucun appel à Brevo).

## 5. Pages légales

- Pages FR/EN : **mentions légales** (éditeur : dénomination, SIREN, adresse de la fiche société.com ; directeur de la
  publication ; hébergeurs Hostinger, Cloudflare, RunPod ; contact), **CGV/CGU** (service, formules et crédits, remise
  à zéro mensuelle, packs, résiliation, remboursements, droit de rétractation et renonciation, droits sur les vidéos —
  l'utilisateur garantit ses droits, Clipy n'en revendique aucun —, responsabilité, droit applicable), **confidentialité**
  (données, finalités, durées : sources 30 j, clips 90 j, compte jusqu'à suppression ; sous-traitants : Stripe, Brevo,
  Cloudflare, RunPod, Anthropic ; droits RGPD ; contact).
- Liens dans le pied de page de toutes les pages ; acceptation des CGU à l'inscription (case obligatoire, date gardée
  en base).
- Checkout : case obligatoire « Je demande l'exécution immédiate et je renonce à mon droit de rétractation dès
  l'utilisation de mes crédits » (texte personnalisé de Stripe Checkout) et lien vers les CGV.
- **Suppression du compte** depuis les paramètres (confirmation par mot de passe) : abonnement résilié, fichiers et
  données personnelles supprimés ; seuls restent les éléments imposés par la loi (factures chez Stripe).
- Textes standards et sérieux ; relecture par un avocat recommandée avant l'ouverture large (mention dans la doc).

## 6. Sécurité de l'application

- Limites de débit (table en base, par IP et par compte, 429) : inscription, connexion, mot de passe oublié, renvoi de
  confirmation, `/feedback`, `/auth/username-available`, ajout de vidéo ; compteurs séparés pour la connexion et le
  changement de mot de passe.
- Cookie de session `Secure` + `HttpOnly` + `SameSite=Lax` en prod ; vérification d'origine inchangée
  (`CF_ALLOWED_ORIGINS=https://clipy.fr`).
- R2 prod : CORS et cycle de vie appliqués par `clip storage cors` / `clip storage lifecycle` ; clé limitée au bucket.
- Stripe : secret de webhook de prod, point d'accès `https://clipy.fr/backend/billing/webhook`.

## 7. Sauvegardes et surveillance

- Service `backup` : `pg_dump` chaque nuit, compressé, envoyé dans le bucket R2 `clipy-backups` (clé dédiée), gardé
  30 jours (règle de cycle de vie) ; `scripts/restore.sh <date>` documenté et testé sur une base jetable.
- Route `GET /health` : base, stockage, âge de la plus vieille tâche en attente ; surveillée par un service externe
  gratuit (UptimeRobot ou équivalent, documenté) qui alerte l'utilisateur par e-mail.
- Alertes par e-mail à l'administrateur (`CF_ADMIN_EMAIL`) : plus de 5 tâches en échec définitif en une heure,
  webhook Stripe en erreur, sauvegarde échouée.

## 8. Tests

- Configuration : démarrage refusé en prod sans secret requis ; `noindex` hors prod.
- E-mails : jetons de confirmation et de mot de passe (expiration, usage unique, sessions fermées), blocage des comptes
  non confirmés, envoi « clips prêts » et « crédits bas » (une fois par période), langue.
- Limites de débit : chaque route, compteurs séparés.
- Pages légales et pied de page : présence FR/EN, case CGU à l'inscription, matrice responsive et Lighthouse.
- Suppression de compte : données et fichiers supprimés, abonnement résilié (Stripe simulé).
- Sauvegarde/restauration : script sur une base jetable.
- Déploiement : `compose.prod.yaml` valide (`docker compose config`), Caddyfile validé (`caddy validate`), CI verte.
- Vérification manuelle avec l'utilisateur sur le VPS : HTTPS, parcours complet, e-mails reçus (SPF/DKIM OK),
  sauvegarde présente dans R2, alerte de surveillance reçue après un arrêt volontaire.
