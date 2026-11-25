# Mise en ligne de Clipy (clipy.fr)

Guide d'exploitation de la production : installation, mise à jour, retour arrière, sauvegardes, surveillance.

## 1. Vue d'ensemble

```
navigateur → Caddy (443) → web:3000 (relais /backend) → api:8000
Stripe     → Caddy → api:8000            (webhook /backend/billing/webhook, corps intact pour la signature)
api, worker-io, backup ↔ db (PostgreSQL)  ·  fichiers : R2 (clipy-prod)  ·  sauvegardes : R2 (clipy-backups)
images : ghcr.io/eliesi/clipy-api:<sha>, clipy-web:<sha> et clipy-gpu:<sha> (+ latest), construites par GitHub Actions
calcul GPU : RunPod Serverless (répartiteur du worker-io) ou PC (API des workers, sans accès à la base) ; YouTube : PC
```

Caddy répond 404 sur `/backend/admin*` et `/backend/tasks*` : l'administration passe par la ligne de commande sur le
VPS (`docker compose exec api clip …`).

## 2. Fichiers

Dans le dépôt : `compose.prod.yaml`, `deploy/Caddyfile`, `.env.prod.example`, `scripts/deploy.sh` (depuis le PC),
`scripts/deploy-remote.sh` (exécuté sur le VPS par `deploy.sh`), `scripts/vps-setup.sh`, `scripts/restore.sh`,
`scripts/check-deploy.sh`, `compose.gpu.yaml`, `.env.gpu.example` et `docker/gpu.prod.Dockerfile` (worker GPU du PC et image `clipy-gpu`),
`.github/workflows/ci.yml` (tests sur les PR) et `.github/workflows/images.yml` (images `clipy-api`, `clipy-web` et
`clipy-gpu` publiées sur GHCR).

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
| `CF_STRIPE_WEBHOOK_SECRET` | Stripe, Webhooks, point d'accès `https://www.clipy.fr/backend/billing/webhook` avec `checkout.session.completed`, `checkout.session.async_payment_succeeded`, `invoice.paid`, `invoice.payment_failed`, `customer.subscription.updated`, `customer.subscription.deleted`, `charge.refunded` (affiliation) | `whsec_…` |
| `CF_RESEND_API_KEY` | Resend, API Keys, clé « clipy-prod » en *Sending access* limitée au domaine `clipy.fr` (sinon `CF_BREVO_API_KEY`, clé Brevo) | `re_…` |
| `ANTHROPIC_API_KEY` | console Anthropic, avec limite de dépense | `sk-ant-…` |
| `CF_RUNPOD_API_KEY`, `CF_RUNPOD_ENDPOINT_ID` | RunPod, Settings, API Keys (clé limitée au point d'accès) ; identifiant du point d'accès `clipy-gpu` | clé `rpa_…`, identifiant court |
| `CF_WORKER_TOKEN_LOCAL` | `openssl rand -hex 32` ; le même dans `.env.gpu` du PC (`CF_WORKER_TOKEN`) | 64 caractères hexadécimaux |
| `CF_ELEVENLABS_KEY`, `CF_TWITCH_CLIENT_ID`, `CF_TWITCH_CLIENT_SECRET` | ElevenLabs (Scribe) et console développeur Twitch ; facultatifs, aussi utilisés par les workers GPU | clés du fournisseur |
| `CF_ADMIN_EMAIL` | boîte qui reçoit les alertes | adresse e-mail |
| `ACME_EMAIL` | adresse de contact des certificats Let's Encrypt | adresse e-mail |

`.env.prod` n'existe que sur le VPS, droits 600 ; il n'est jamais copié sur le PC ni affiché, ni commité. Au démarrage
en production, chaque réglage manquant est nommé dans l'erreur (jamais sa valeur).

## 5. Mettre à jour

1. Lancer `./scripts/test.sh --tout` sur la branche, puis fusionner `develop` dans `main`.
2. Attendre le workflow « Images » (vert), qui publie `clipy-api` et `clipy-web` pour le SHA et `latest`.
3. `./scripts/deploy.sh latest` (ou un SHA précis).
4. Si le déploiement touche `clipfactory/` ou `prompts/` : le même workflow publie aussi l'image `clipy-gpu` ; mettre
   le point d'accès RunPod sur ce SHA (docs/runpod.md §3) et mettre à jour le PC
   (`docker compose -f compose.gpu.yaml up -d --build`).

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

Resend, expéditeur `Clipy <no-reply@clipy.fr>`, région eu-west-1. Enregistrements DNS donnés par Resend (Domains) :
DKIM `resend._domainkey`, MX et SPF du sous-domaine `send` (adresse de retour), DMARC `v=DMARC1; p=none;
rua=mailto:<adresse>`. Brevo reste possible (clé `CF_BREVO_API_KEY`, Resend vide) : ses enregistrements (code TXT,
DKIM, SPF `include:spf.brevo.com`) peuvent rester en place. Dans la source d'un e-mail reçu : `spf=pass` et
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

## 11. Calcul GPU et worker du PC

RunPod Serverless est le calcul par défaut (`CF_GPU_MODE=runpod`) ; le PC (`compose.gpu.yaml`) l'aide ou le remplace.
Procédure complète de RunPod, modes, coûts et pannes : `docs/runpod.md`. La base n'est jamais exposée : le worker du
PC et les machines RunPod ne la voient pas.

**Worker du PC (D2).** Il n'a aucune variable de base : il demande ses tâches à l'API des workers
(`CF_API_URL=https://www.clipy.fr/backend`, jeton `CF_WORKER_TOKEN`) et lit ou écrit les fichiers dans R2.

1. Créer `.env.gpu` depuis `.env.gpu.example` (jamais commité) et le remplir (voir les variables ci-dessous).
2. Arrêter le worker de développement : `docker compose stop worker-gpu`.
3. Démarrer : `docker compose -f compose.gpu.yaml up -d --build` ; journaux : `docker compose -f compose.gpu.yaml
   logs -f worker-gpu` ; arrêt : `docker compose -f compose.gpu.yaml down`.

Variables du worker (`.env.gpu` du PC ; les mêmes, sauf la dernière ligne, sont les secrets du point d'accès
RunPod). Aucune n'est une adresse de base de données.

- `CF_S3_ENDPOINT`, `CF_S3_REGION`, `CF_S3_BUCKET`, `CF_S3_ACCESS_KEY_ID`, `CF_S3_SECRET_ACCESS_KEY` : clé R2
  « workers », limitée au bucket `clipy-prod`.
- `CF_ELEVENLABS_KEY` : sous-titres par Scribe (vide : Whisper).
- `CF_TWITCH_CLIENT_ID`, `CF_TWITCH_CLIENT_SECRET` : clips des spectateurs d'une rediff (vides : signalé, sans bloquer).
- `CF_BRAIN_BACKEND=anthropic_api`, `ANTHROPIC_API_KEY`, `CF_BRAIN_MODEL` : cerveau de la pré-analyse (`claude_code`
  est absent de l'image : échec).
- `CF_WHISPER_MODEL`, `CF_MODELS_DIR`, `CF_CACHE_DIR` : facultatifs.
- PC seulement : `CF_WORKER_REMOTE=1`, `CF_API_URL`, `CF_WORKER_TOKEN` (= `CF_WORKER_TOKEN_LOCAL` du VPS),
  `CF_WORKER_NAME`.

**YouTube reste sur le PC après D2.** YouTube bloque les adresses de centre de données (VPS, RunPod) : le
téléchargement d'un lien YouTube (tâche `INGEST_REMOTE`, `CF_YOUTUBE_INGEST_ON_GPU=true`) et sa pré-analyse (tâche
marquée `pc_only`) ne sont tirés que par le PC. En mode `runpod` seul, les liens YouTube attendent donc tant que le
PC est éteint ; les rediffs Twitch et les fichiers envoyés vont sur RunPod. Garder `CF_YOUTUBE_API_KEY` (aperçu des
liens) et `CF_YOUTUBE_INGEST_ON_GPU=true` dans `.env.prod`, jusqu'au chantier « téléchargement YouTube autonome ».

**YouTube sans le PC.** Avec `CF_YOUTUBE_COOKIES_B64` (cookies d'un compte Google dédié) et `CF_YOUTUBE_PROXY`
(proxy ISP IPRoyal) dans `.env.prod`, le worker-io télécharge les liens YouTube et les pré-analyses partent sur RunPod
avec ces réglages (entrées de la tâche) : le PC n'est plus nécessaire. Cookies : navigation privée connectée au compte
dédié, extension « Get cookies.txt LOCALLY », fichier dans `secrets/yt-cookies.txt`, puis
`./scripts/youtube-cookies.sh` depuis le PC (ne jamais se déconnecter de cette session). Contrôle :
`docker compose exec api clip youtube check`. Alerte `youtube_blocked` à `CF_ADMIN_EMAIL` dès qu'une tâche échoue
sur « not a bot » ou que l'essai du worker-io (toutes les 6 h) échoue : réexporter les cookies.

**Depuis la fin du proxy (2026-11-25).** L'abonnement IPRoyal est résilié : sans proxy, le VPS lit encore la liste
« Vidéos » d'une chaîne (yt-dlp à plat) mais plus une vidéo (« Sign in to confirm you're not a bot »). Donc :
- retirer `CF_YOUTUBE_PROXY` et `CF_YOUTUBE_COOKIES_B64` de `.env.prod` (sinon l'essai régulier alerte pour rien et
  les liens YouTube partent sur le worker-io, qui échoue) ; garder `CF_YOUTUBE_API_KEY` ;
- agent : la découverte lit la chaîne à plat depuis le VPS, puis date, durée et direct par l'API officielle (sans
  `CF_YOUTUBE_API_KEY`, les chaînes YouTube sont sautées et comptées en erreur) ; recherche des moments et
  téléchargement des passages (`INGEST_REMOTE`) se font sur le PC de l'agent (`CF_WORKER_AGENT_ONLY`), IP résidentielle ;
- clients : les liens YouTube sont refusés à l'ajout (code `youtube_unavailable`, « envoie le fichier ») et le
  propriétaire est prévenu sur Telegram. `CF_YOUTUBE_PUBLIC=1` rétablit l'ancien fonctionnement si un proxy revient.

### Bascule de la mise en service

Avant D2, le PC fait tourner `clipy-gpu-prod` (tunnel SSH et accès direct à la base). Le premier déploiement après la
fusion supprime `compose.tunnel.yaml` sur le VPS et referme la base : cet ancien worker perd alors la base. À faire
en une seule séquence, sur le PC, au moment du déploiement :

1. Avant de déployer : préparer `.env.gpu` (jeton `CF_WORKER_TOKEN_LOCAL` posé dans `.env.prod` du VPS) et
   vérifier qu'aucun rendu n'est en cours. Choisir aussi le mode de départ, sans quoi `api`, `worker-io` et la
   migration refusent de démarrer (en prod, le mode par défaut est `runpod`) :
   - soit le point d'accès RunPod est prêt (docs/runpod.md §4) et `CF_RUNPOD_API_KEY`, `CF_RUNPOD_ENDPOINT_ID` sont
     dans `.env.prod` ;
   - soit `CF_GPU_MODE=local` dans `.env.prod`, avec `CF_WORKER_TOKEN_LOCAL` de 32 caractères au moins : seul le PC
     calcule, RunPod viendra plus tard (`clip gpu mode runpod`).

   En démarrant en `runpod` ou `hybride`, vérifier d'abord qu'aucune pré-analyse YouTube n'est en file : celles créées
   avant D2 n'ont pas la marque `pc_only` et partiraient sur RunPod, où le téléchargement YouTube est bloqué. La
   requête suivante doit être vide (sinon attendre qu'elles finissent, ou démarrer en mode `local`) :
   `ssh clipy "cd /srv/clipy && docker compose exec -T db psql -U clip -d clip -c \"select t.id, v.url from task t
   join video v on v.id = t.video_id where t.kind = 'preanalyze' and t.state in ('pending', 'running',
   'waiting_quota') and v.url ~ '(youtube\.com|youtu\.be)'\""`.
2. Arrêter l'ancien worker et le tunnel : `docker stop clipy-gpu-prod`, puis fermer le tunnel SSH
   (`pkill -f "ssh -N -L 127.0.0.1:15432"` ou fermer son terminal).
3. `./scripts/deploy.sh <sha>` (retire `compose.tunnel.yaml`, recrée `db` sans port publié).
4. Démarrer le nouveau : `docker compose -f compose.gpu.yaml up -d --build`.
5. Contrôles : `docker compose -f compose.gpu.yaml logs --tail 50 worker-gpu` (aucune erreur 401 ni 308), puis
   `ssh clipy "cd /srv/clipy && docker compose exec api clip gpu status"` (PC présent). L'ancien fichier
   `.env.gpu-prod` peut alors être supprimé du PC.

## 12. Pages légales

`config/legal.yaml` est le seul endroit où figure l'identité de l'éditeur (mentions légales, CGV, confidentialité).
Changer `version` à chaque modification des CGU/CGV (le consentement de chaque compte en garde la trace). Un
médiateur de la consommation est obligatoire pour vendre à des particuliers : tant qu'il n'est pas renseigné, la
section « Médiation » reste masquée (choix assumé pour la bêta : l'obligation, art. L612-1 du Code de la consommation,
est à régler avant l'ouverture large). Une relecture par un avocat est recommandée avant l'ouverture large.

## 13. Stripe en mode réel

1. Prix : `docker compose exec api clip billing catalogue --appliquer` crée les produits et prix d'après
   `config/landing.yaml` (clés `plan_decouverte`, `plan_clippeur`, `plan_pro`, `pack_clips_20`, `pack_hours_5`,
   métadonnées `clips`, `minutes` et `plan`) et règle le portail ; pied de facture « TVA non applicable, art. 293 B du
   CGI », nouveau webhook (mêmes adresse et événements).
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

## 15. Statistiques de visite

- **Umami** (service `umami`, base `umami` du même PostgreSQL, créée par `scripts/deploy-remote.sh`) : tableau de bord sur
  https://stats.clipy.fr (enregistrement DNS `stats` → IP du VPS, sans le proxy de Cloudflare). Le script et l'envoi
  passent par www (`/stats/script.js`, `/stats/api/send`, deploy/Caddyfile) ; pages de l'app non envoyées
  (web/src/lib/stats.ts).
- **Installation, une fois** après le premier déploiement : `SITE_ID=<STATS_ID de web/src/lib/stats.ts>
  ./scripts/umami-setup.sh` dans /srv/clipy ; identifiants dans `/srv/clipy/umami-admin.txt`.
- **Mesure interne** (`clip trafic`, clipfactory/traffic.py) : visiteurs, inscrits et abonnés par jour et par provenance
  (`?utm_source=…&utm_campaign=…`). Les deux mesures sont purgées après 13 mois (maintenance du worker-io).
