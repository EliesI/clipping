# Mise en ligne de Clipy (clipy.fr)

Guide d'exploitation de la production : installation, mise à jour, retour arrière, sauvegardes, surveillance.

## 1. Vue d'ensemble

```
navigateur → Caddy (443) → web:3000 (relais /backend) → api:8000
Stripe     → Caddy → api:8000            (webhook /backend/billing/webhook, corps intact pour la signature)
api, worker-io, backup ↔ db (PostgreSQL)  ·  fichiers : R2 (clipy-prod)  ·  sauvegardes : R2 (clipy-backups)
images : ghcr.io/eliesi/clipy-api:<sha> et clipy-web:<sha> (+ latest), construites par GitHub Actions
worker GPU : sur le PC, relié à la base par un tunnel SSH (provisoire, jusqu'à D2 : calcul distant)
```

Caddy répond 404 sur `/backend/admin*` et `/backend/tasks*` : l'administration passe par la ligne de commande sur le
VPS (`docker compose exec api clip …`).

## 2. Fichiers

Dans le dépôt : `compose.prod.yaml`, `deploy/Caddyfile`, `.env.prod.example`, `scripts/deploy.sh` (depuis le PC),
`scripts/deploy-remote.sh` (exécuté sur le VPS par `deploy.sh`), `scripts/vps-setup.sh`, `scripts/restore.sh`,
`scripts/check-deploy.sh`, `deploy/compose.tunnel.yaml` (pont provisoire), `.github/workflows/ci.yml` (tests sur les
PR) et `.github/workflows/images.yml` (images publiées sur GHCR).

Sur le VPS, dans `/srv/clipy` : `compose.prod.yaml`, `Caddyfile`, `restore.sh`, `.env.prod`, `.env`, `DEPLOYED`.

## 3. Première installation

1. Services externes : DNS, Brevo, Cloudflare R2, Stripe (mode test), Anthropic, jeton GitHub `read:packages`,
   UptimeRobot. DNS : `A @` et `A www` vers l'IP du VPS, **pas d'enregistrement AAAA** (sans IPv6 dans Docker, tous
   les visiteurs IPv6 partageraient la même adresse privée, donc les mêmes limites de débit), pas de proxy CDN.
2. VPS : `ssh root@<IP> "CLIPY_USER=clipy SSH_PUBKEY='$(cat ~/.ssh/clipy_vps.pub)' bash -s" < scripts/vps-setup.sh`,
   puis `ssh -t clipy 'docker login ghcr.io -u EliesI'` (jeton `read:packages`).
3. Secrets : `scp .env.prod.example clipy:/srv/clipy/.env.prod`, puis `ssh -t clipy 'chmod 600 /srv/clipy/.env.prod &&
   nano /srv/clipy/.env.prod'` et remplir chaque valeur vide. Contrôle sans rien afficher :
   `ssh clipy "grep -cE '^[A-Z_]+=$' /srv/clipy/.env.prod"` doit donner `0`.
4. Premier déploiement : `./scripts/deploy.sh latest`.
5. Réglages du stockage et de Stripe : `docker compose run --rm api clip storage cors`, `clip storage lifecycle
   --days 120`, `docker compose run --rm backup python -m clipfactory.backup lifecycle --days 30`,
   `docker compose run --rm api clip billing portal-setup`.

## 4. Secrets de production

| Réglage | Où l'obtenir | Forme |
|---|---|---|
| `CF_ADMIN_TOKEN` | `openssl rand -hex 32` sur le VPS | 64 caractères hexadécimaux |
| `POSTGRES_PASSWORD` et `CF_DATABASE_URL` | `openssl rand -hex 32` ; même mot de passe dans les deux | `postgresql+psycopg://clip:…@db:5432/clip` |
| `CF_S3_ACCESS_KEY_ID`, `CF_S3_SECRET_ACCESS_KEY`, `CF_S3_ENDPOINT` | Cloudflare R2, jeton « Object Read & Write » limité au bucket `clipy-prod` | `https://<compte>.eu.r2.cloudflarestorage.com` |
| `CF_BACKUP_ACCESS_KEY_ID`, `CF_BACKUP_SECRET_ACCESS_KEY` | R2, second jeton limité à `clipy-backups` | idem |
| `CF_STRIPE_SECRET_KEY` | Stripe, Developers, clés API | `sk_test_…` puis `sk_live_…` |
| `CF_STRIPE_WEBHOOK_SECRET` | Stripe, Webhooks, point d'accès `https://www.clipy.fr/backend/billing/webhook` avec `checkout.session.completed`, `invoice.paid`, `invoice.payment_failed`, `customer.subscription.updated`, `customer.subscription.deleted` | `whsec_…` |
| `CF_BREVO_API_KEY` | Brevo, SMTP et API, clé « clipy-prod » | `xkeysib-…` |
| `ANTHROPIC_API_KEY` | console Anthropic, avec limite de dépense | `sk-ant-…` |
| `CF_ADMIN_EMAIL` | boîte qui reçoit les alertes | adresse e-mail |
| `ACME_EMAIL` | adresse de contact des certificats Let's Encrypt | adresse e-mail |

`.env.prod` n'existe que sur le VPS, droits 600 ; il n'est jamais copié sur le PC ni affiché, ni commité. Au démarrage
en production, chaque réglage manquant est nommé dans l'erreur (jamais sa valeur).

## 5. Mettre à jour

1. Lancer `./scripts/test.sh --tout` sur la branche, puis fusionner `develop` dans `main`.
2. Attendre le workflow « Images » (vert), qui publie `clipy-api` et `clipy-web` pour le SHA et `latest`.
3. `./scripts/deploy.sh latest` (ou un SHA précis).

Le script copie `compose.prod.yaml`, le `Caddyfile` et `restore.sh`, puis, sur le VPS : tire les images, fait une
sauvegarde `predeploy`, applique les migrations, redémarre les services et vérifie `/backend/health`. Il écrit le SHA
déployé dans `/srv/clipy/DEPLOYED` (1re ligne : version courante, 2e ligne : précédente). `DEPLOY_DRY_RUN=1` affiche
les actions sans rien envoyer.

## 6. Revenir en arrière

```bash
ssh clipy cat /srv/clipy/DEPLOYED          # 2e ligne : version précédente
./scripts/deploy.sh <sha>
```

Si la base est à une révision que l'ancienne image ne connaît pas, `deploy.sh` saute la migration (avertissement) et
redémarre quand même. Les migrations ne sont pas défaites : chaque migration doit rester compatible avec la version précédente du code. En
dernier recours, restaurer la base : `./restore.sh <date|clé> --production` (voir section 7 ; la sauvegarde `predeploy`
prise avant le déploiement se restaure par sa clé complète, visible avec `./restore.sh --liste`).

## 7. Sauvegardes

Chaque nuit à 3 h (Paris), dans `clipy-backups/db/`, conservées 30 jours. Sur le VPS, dans `/srv/clipy` :

```bash
./restore.sh --liste                         # sauvegardes disponibles
./restore.sh AAAA-MM-JJ                      # vérification dans une base jetable (comptes, vidéos, clips)
./restore.sh db/clip-AAAA-MM-JJTHHMMSSZ-predeploy.dump --production   # une clé précise (date : la dernière, hors prerestore)
./restore.sh AAAA-MM-JJ --production         # remplace la base de production (confirmation demandée)
docker compose run --rm backup python -m clipfactory.backup run     # sauvegarde manuelle
```

## 8. Surveillance et alertes

- UptimeRobot, toutes les 5 minutes, alerte par e-mail : moniteur mot-clé `https://www.clipy.fr/backend/health`
  (mot-clé `"status":"ok"`) et moniteur HTTP(S) `https://www.clipy.fr/fr`.
- Alertes envoyées à `CF_ADMIN_EMAIL` : plus de 5 tâches en échec définitif en une heure, webhook Stripe en erreur,
  sauvegarde échouée ; une par heure et par sujet.
- Journaux : `docker compose logs --since 1h api worker-io`.

## 9. E-mails

Brevo, expéditeur `Clipy <no-reply@clipy.fr>`. Enregistrements DNS à créer chez le registraire : code Brevo (TXT
`brevo-code:…`), DKIM (copiés tels quels), SPF `v=spf1 include:spf.brevo.com ~all` (fusionné avec un SPF existant, un
seul enregistrement), DMARC `v=DMARC1; p=none; rua=mailto:<adresse>`. Dans la source d'un e-mail reçu : `spf=pass` et
`dkim=pass`. Hors production, aucun e-mail n'est envoyé : ils sont écrits dans les journaux
(`docker compose logs worker-io | grep "e-mail non envoyé"`) et lisibles par `GET /admin/mails?to=<adresse>`.

## 10. Sécurité du serveur

`vps-setup.sh` crée l'utilisateur `clipy` (clé SSH seule, root et mot de passe refusés), installe Docker, ouvre
seulement les ports 22, 80 et 443 (ufw) et configure fail2ban (5 échecs en 10 minutes). Vérifications :

```bash
sudo ufw status
sudo fail2ban-client status sshd
ssh -o PubkeyAuthentication=no clipy@clipy.fr      # doit être refusé (Permission denied (publickey))
nc -zv -w 3 clipy.fr 5432                          # base fermée depuis Internet
```

## 11. Worker GPU provisoire (jusqu'à D2)

1. `scp deploy/compose.tunnel.yaml clipy:/srv/clipy/` puis `./scripts/deploy.sh <sha déployé>` : PostgreSQL est publié
   sur la boucle locale du VPS seulement.
2. Sur le PC, créer `.env.gpu-prod` (jamais commité) : `CF_DATABASE_URL=postgresql+psycopg://clip:<mot de
   passe>@127.0.0.1:15432/clip`, les réglages `CF_S3_*` de `clipy-prod`, `CF_S3_BUCKET=clipy-prod`,
   `CF_S3_REGION=auto`, `CF_SITE_URL=https://www.clipy.fr` et `CF_ENV_FILE=` (vide).
3. Tunnel : `ssh -N -L 127.0.0.1:15432:127.0.0.1:5432 clipy &`. Arrêter le worker local (`docker compose stop
   worker-gpu`), puis :
   `docker run --rm --gpus all --network host --env-file .env.gpu-prod -e NVIDIA_DRIVER_CAPABILITIES=compute,video,utility
   -v "$PWD:/app" -v clipping_model-cache:/root/.cache clipping-worker-gpu python -m clipfactory.workers.run gpu`
   (image construite par `docker compose build worker-gpu`).
4. YouTube bloque l'IP du VPS : renseigner `CF_YOUTUBE_API_KEY` (clé YouTube Data API v3, aperçu des liens) et
   `CF_YOUTUBE_INGEST_ON_GPU=true` (téléchargement par le worker GPU) ; le PC doit donc tourner pour YouTube, jusqu'au
   chantier « téléchargement YouTube autonome ».
5. Fin : supprimer `/srv/clipy/compose.tunnel.yaml` et redéployer quand D2 prend le relais.

## 12. Pages légales

`config/legal.yaml` est le seul endroit où figure l'identité de l'éditeur (mentions légales, CGV, confidentialité).
Changer `version` à chaque modification des CGU/CGV (le consentement de chaque compte en garde la trace). Un
médiateur de la consommation est obligatoire pour vendre à des particuliers : tant qu'il n'est pas renseigné, la
section « Médiation » reste masquée (choix assumé pour la bêta : l'obligation, art. L612-1 du Code de la consommation,
est à régler avant l'ouverture large). Une relecture par un avocat est recommandée avant l'ouverture large.

## 13. Stripe en mode réel

1. Recréer les trois produits et six prix en mode réel (clés de recherche `plan_decouverte`, `plan_clippeur`,
   `plan_pro`, `pack_100`, `pack_500`, `pack_1500`, métadonnée `credits` : 120, 600, 2000, 100, 500, 1500), pied de
   facture « TVA non applicable, art. 293 B du CGI », nouveau webhook (mêmes adresse et événements).
2. Remplacer `CF_STRIPE_SECRET_KEY` et `CF_STRIPE_WEBHOOK_SECRET` dans `/srv/clipy/.env.prod`, puis :
   `ssh clipy 'cd /srv/clipy && docker compose up -d --force-recreate api worker-io backup && docker compose run --rm
   api clip billing portal-setup'`.
3. Renseigner l'URL des CGV (page des CGV du site, chemin `/cgv` en français) dans Stripe, Paramètres, Informations
   publiques (« Public details ») : la case de consentement (`consent_collection.terms_of_service`) l'exige, sinon
   chaque Checkout échoue.
4. Essai réel avec sa propre carte, puis remboursement depuis Stripe et résiliation dans le portail.

## 14. Politique de sécurité du contenu (CSP)

La politique est posée en mode rapport (`Content-Security-Policy-Report-Only`) : rien n'est bloqué, le navigateur
poste chaque violation sur `/backend/csp-report`, que l'API journalise au niveau WARNING (logger `clipfactory.csp` :
directive, adresse bloquée, page). En production la pose Caddy (`deploy/Caddyfile`, bloc `securite`, adresse du
stockage dans `CSP_STORAGE` = `CF_S3_PUBLIC_ENDPOINT`) ; en local, `web/next.config.ts`. Les deux listes doivent rester
identiques (`tests/test_csp.py`).

Passage en mode bloquant, après une semaine sans rapport (`ssh clipy 'cd /srv/clipy && docker compose logs --since
168h api | grep "csp violation"'`, à part les extensions de navigateur) : dans `deploy/Caddyfile`, renommer
`Content-Security-Policy-Report-Only` en `Content-Security-Policy` (garder `report-uri`), `./scripts/deploy.sh`, puis
parcourir inscription, Abonnement, retour de Stripe, éditeur et lecture d'un clip. En cas de blocage inattendu,
revenir au nom d'origine et redéployer.
