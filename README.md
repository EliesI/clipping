# Usine à clips

Transforme une vidéo longue en clips verticaux 9:16 sous-titrés, avec titre, légende et hashtags pour
TikTok, YouTube Shorts et Instagram Reels. Tout tourne en local dans Docker, sur le GPU.

## Installation

1. NVIDIA Container Toolkit installé (le GPU doit être visible dans Docker).
2. `cp .env.example .env`, puis :
   - cerveau par abonnement (usage personnel) : lancer `claude setup-token` sur l'hôte et coller le jeton dans
     `CLAUDE_CODE_OAUTH_TOKEN` ;
   - ou `CF_BRAIN_BACKEND=anthropic_api` et `ANTHROPIC_API_KEY=…` (obligatoire si l'outil est proposé à d'autres).
3. `docker compose up -d --build`

## Utilisation

```bash
alias clip='docker compose exec api clip'
clip add "https://www.youtube.com/watch?v=…" --profile default   # ou un fichier local
clip status            # dernières vidéos
clip status 1          # clips et temps par étape
clip list --state to_review
clip rerender 12 --template classic
clip regen-meta 12
clip retry 34
```

Un fichier local doit être visible dans le conteneur `api` (le dossier du projet y est monté sur `/app`) :
`clip add data/ma_video.mp4` le copie dans `data/inbox/`.

Les clips sont dans le stockage objet (clés `videos/<vidéo>/clips/<clip>/renders/<modèle>.mp4`, voir « Stockage ») ; l'API est sur http://localhost:8000/docs.

## Stockage

- Les fichiers (source, transcription, rendus, miniatures, fichiers importés) sont dans un stockage objet compatible
  S3. En local, c'est RustFS (service Compose `minio`, qui remplace MinIO, plus distribué) : console sur
  http://localhost:9001, identifiants de dev `clipy` / `clipy-dev-secret`. `data/videos` n'est plus utilisé (gardé en
  sauvegarde après la migration) ; `data/inbox` sert toujours aux fichiers locaux.
- L'API renvoie une redirection vers un lien signé valable 4 h ; le navigateur doit joindre `CF_S3_PUBLIC_ENDPOINT`
  (`http://localhost:9000` en local).
- Conservation : source et transcription 30 jours, fichiers d'un clip 90 jours après son dernier rendu, nettoyés par
  une tâche quotidienne (les clips de démo de la page d'accueil, `config/landing.yaml`, ne sont jamais expirés). Ensuite le site affiche « Clip expiré » ou « Source expirée : retouche impossible ».
- Migration des données existantes : `docker compose exec api clip storage migrate [--dry-run] [--with-debug]`
  (relançable, liste les fichiers manquants).
- R2 staging : copier `.env.staging.example` en `.env.staging` (ignoré par git, jeton R2 limité au bucket), puis
  `CF_EXTRA_ENV_FILE=.env.staging docker compose up -d api worker-io worker-gpu` et, une seule fois,
  `docker compose exec api clip storage cors` et `clip storage lifecycle`. Retour en local : relancer sans la variable.
- Tests : bucket `clipy-test` (`clipy-test-gpu` pour le GPU), vidé à chaque test ; jamais R2.

## Formules et paiement

- Formules (spec `docs/superpowers/specs/2026-10-12-formules-clips-heures-design.md`) : Découverte 10 € = 4 h de
  rediff analysées + 30 clips, Clippeur 29 € = 10 h + 70 clips, Pro 59 € = 20 h + 145 clips par mois. Packs
  « +20 clips » 9,99 € et « +5 h de rediff » 5,99 €, réservés aux abonnés, jamais remis à zéro. Deux soldes : minutes
  d'analyse (une vidéo longue débite les minutes commencées de sa plage) et clips (1 par moment choisi ou vidéo
  courte). Le quota du mois est remis à zéro au renouvellement et consommé avant les packs. Prix nets, TVA non
  applicable (art. 293 B du CGI). Éditeur : 10 nouveaux rendus au plus par clip.
- Mise en route en mode test : clés dans `.env` (`CF_STRIPE_SECRET_KEY`, `CF_STRIPE_WEBHOOK_SECRET` obtenu par
  `docker compose --profile tools run --rm stripe-cli listen --print-secret`), puis `docker compose up -d api worker-io`,
  `docker compose --profile tools up -d stripe-cli` et, une seule fois, `docker compose exec api clip billing portal-setup`.
  Les prix sont retrouvés par clé de recherche (`plan_*`, `pack_*`) ; les quantités viennent de leurs métadonnées
  `clips` et `minutes` ; `clip billing catalogue [--appliquer]` crée ou met à jour les prix d'après `config/landing.yaml`.
- Ajout de vidéo depuis le site : lien ou fichier jusqu'à 4 Go, plage facultative, solde réservé à l'ajout et
  rendu si l'ingestion, la transcription ou la sélection échoue, si la recherche ne trouve rien ou si la vidéo est un
  doublon du même compte (jamais plus que la plage payée n'est traité). 3 vidéos au plus
  en traitement. Même lien et même plage : vidéo existante, sans débit ; autre plage : nouvelle vidéo. Les envois non
  utilisés sont supprimés après 24 h. Plus de plafond de clips.
- Formule supérieure : la différence de clips et de minutes est accordée au prorata du temps restant de la période. Packs payés
  par carte seulement.
- Résiliation : le quota du mois expire, les packs sont gardés.
- Administration : `clip credits <email> [--ajuster N --unite clips|minutes --note "…"]`, `clip credits check`,
  `clip marge [--jours 30]` (marge réelle par formule, à lancer chaque mois), `clip unlimited <email>
  [--off]`, `clip usage <email> [--depuis AAAA-MM-JJ]`, `clip usage --tous` ; tarifs du cerveau dans `config/costs.yaml`.
- Affiliation (spec `docs/superpowers/specs/2026-10-11-affiliation-design.md`) : `clip affilie creer <email> <slug>
  [--taux 25 --mois 12 --reduction 20 --manuel]`, `clip affilie liste|voir|modifier`, `clip affilie rattacher <client>
  <slug>`, `clip affilie payer <slug> --reference "…"` (virement fait à la main) ou `clip affilie payer --auto`
  (virements Stripe Connect, sinon chaque nuit). Lien `clipy.fr/?ref=<slug>`, cookie de 60 jours.
- Tests : Stripe toujours simulé (`tests/stripe_fakes.py`) ; parcours réel facultatif :
  `E2E_STRIPE=1 E2E_PYTEST_ARGS='test_checkout.py' docker compose --profile tools run --rm e2e`.

## Site (page d'accueil, comptes, backoffice)

```bash
docker compose up -d web      # puis ouvrir http://localhost:3010/fr (ou /en)
```

1. Renseigner `CF_ADMIN_TOKEN` dans `.env` (longue chaîne aléatoire, ex. `openssl rand -hex 32`) : la commande
   `clip` s'en sert pour parler à l'API.
2. Créer son compte sur http://localhost:3010/fr/inscription (`/en/signup` en anglais) : e-mail, pseudo (@), mot de passe.
   La langue se détecte toute seule (navigateur) puis se change dans Paramètres > Profil ; pas de sélecteur de langue.
3. Récupérer les clips existants : `clip assign-owner <email>` (toutes les vidéos sans propriétaire ;
   `--video ID` pour une vidéo précise).
4. Le backoffice (http://localhost:3010/fr/app) liste tes clips par vidéo ; chaque clip a sa page (lecture,
   téléchargement, textes à copier) et un bouton vers l'éditeur (`/fr/app/clips/<id>/edit` ; l'ancienne adresse
   `/clips/<id>/edit` y redirige).

Les e-mails (confirmation d'adresse, mot de passe oublié, clips prêts, forfait bientôt épuisé) passent par Brevo en production
(`CF_ENV=prod`, qui exige tous les secrets). En local, ils ne sont pas envoyés : ils sont écrits dans les journaux
(`docker compose logs worker-io | grep "e-mail non envoyé"`) et `GET /admin/mails?to=<adresse>` les liste pour les
tests. Les limites de débit ne s'appliquent aux adresses privées (réseau Docker) qu'en production.

La page d'accueil se règle dans `config/landing.yaml` (clips de démo, formules indicatives ; le nom « Clipy » est dans `web/src/config/brand.ts`).

Le site n'écrit dans l'API que depuis les adresses de `CF_ALLOWED_ORIGINS` (par défaut localhost:3010 et
127.0.0.1:3010) : l'ouvrir par une autre adresse donne 403 « origine non autorisée », il faut alors l'ajouter dans
`.env`. En production derrière HTTPS, mettre `CF_COOKIE_SECURE=true`.

## Mise en ligne (clipy.fr)

Production sur un VPS Hostinger : Docker Compose, Caddy (HTTPS) et images publiées sur GHCR par GitHub Actions.
`./scripts/deploy.sh <sha|latest>` met à jour la production par SSH ; le retour arrière se fait en redéployant le SHA
précédent (`/srv/clipy/DEPLOYED`). La base est sauvegardée chaque nuit vers R2 (30 jours), avec `restore.sh` pour
vérifier ou restaurer. Détails, secrets et procédures : `docs/deploiement.md`.

## Calcul GPU (RunPod, PC)

Les étapes GPU tournent sur RunPod Serverless (défaut en production) ou sur le PC (`compose.gpu.yaml`) ; aucune
machine GPU ne voit la base. Modes `runpod`, `local` et `hybride` : `clip gpu mode [mode]` et `clip gpu status`.
Contrôle de RunPod : `clip runpod check [--ping]` ; coûts : `clip usage --runpod` et `clip bench <vidéo>`. Pour
essayer le mode distant en local : `docker compose stop worker-gpu && docker compose --profile distant up -d
worker-gpu-distant` (service `worker-gpu-distant`). YouTube reste sur le PC. Détails : `docs/runpod.md`.

## Éditeur de montage

Retouche d'un clip dans le navigateur (aperçu en direct, timeline, inspecteur, rendu), réservée au propriétaire du
clip : depuis le backoffice, bouton « Modifier dans l'éditeur ».

On peut y retoucher le découpage (début et fin), les mots des sous-titres (texte, minutage, masquage), le style, les
plans de cadrage et les éléments ajoutés (textes, images, vidéos, musique baissée automatiquement sous la voix).
Les modifications sont enregistrées automatiquement ; « Rendre » produit la vidéo à partir du montage enregistré, puis
propose le téléchargement.
Un clip sans retouche reste à l'automatique.

Raccourcis : Espace (lecture/pause), ←/→ (image précédente/suivante), C (couper à la tête de lecture), Ctrl+Z / Ctrl+Y
(annuler / rétablir).

Les fichiers importés dans l'éditeur sont rangés dans le stockage objet, sous `videos/<vidéo>/clips/<clip>/assets/`.

Tests :

```bash
docker compose run --rm web npm test                            # tests unitaires web, dont les règles de l'interface (src/rules.test.ts)
docker compose run --rm web npx tsc --noEmit                    # types
docker compose run --rm test pytest -q                          # tests de l'API
E2E_CLIP_ID=13 docker compose --profile tools run --rm e2e      # bout en bout (≈ 9 min) : parcours, éditeur et matrice (pile démarrée, clip déjà analysé, CF_ADMIN_TOKEN requis)
docker compose --profile tools run --rm e2e pytest -q -m "not matrix"   # les parcours seuls, sans la matrice
```

La matrice (`web/e2e/test_matrix.py`, ≈ 3 min 30) passe chaque page de `web/e2e/pages.py` en fr/en, clair/sombre, à
360, 390, 768, 1024 et 1440 px : aucun débordement horizontal hors conteneur `data-scroll-x`, aucune violation axe
WCAG 2.1 AA, capture dans `web/e2e/artifacts/` (ignoré par git). Elle donne au clip testé un titre TikTok de 120
caractères sans espace, puis remet à l'identique en base les lignes `clip` et `clip_metadata` du clip. Si elle est
tuée brutalement, remettre le titre à la main (clip 13, dont le titre TikTok d'origine est vide) :
`docker compose exec db psql -U clip -d clip -c "update clip_metadata set title = null, edited = false where clip_id = 13 and platform = 'tiktok'"`.

### Accessibilité

```bash
docker compose --profile tools run --rm e2e pytest -q -m matrix      # matrice : axe WCAG 2.1 AA, 5 largeurs, fr/en, clair/sombre
docker compose --profile tools run --rm lighthouse                   # audit Lighthouse (≈ 2 min, 7 min au premier npm install)
```

Lighthouse (`web/e2e/lighthouse/run.mjs`, catégorie accessibilité, pile démarrée, CF_ADMIN_TOKEN requis) audite
`/fr`, `/fr/connexion`, `/fr/app`, l'éditeur du clip `E2E_CLIP_ID`, `/en` et `/en/app`, en clair et en sombre
(cookie `theme`). Il échoue si un score est < 0,95 ou si l'audit `color-contrast` n'est pas à 1. Comme les tests e2e,
il rattache le temps de l'audit la vidéo du clip à un compte jetable (`lh-…@exemple.test`), puis la rend à son
propriétaire et supprime le compte : ne pas le lancer en même temps que le test e2e (même vidéo).
Si la vidéo ne peut pas être rendue, le compte `lh-…` est conservé et la commande de récupération s'affiche :
`clip assign-owner <email du propriétaire d'avant> --video <N>`, puis supprimer le compte jetable.

Pour ajouter une page au backoffice : `docs/backoffice.md`.

Le test de bout en bout modifie un mot, recharge, lance un rendu, puis efface le montage et relance le rendu
automatique du clip (modèle du profil), dont il attend la fin. Le contrôle qualité n'est pas refait par ce
rendu : l'état et le rapport de contrôle du clip restent ceux laissés par le rendu monté.

Il rattache le temps du test la vidéo du clip à un compte jetable (`e2e-…@exemple.test`), puis la rend à son
propriétaire et supprime ce compte. S'il est tué brutalement (Ctrl+C répété, conteneur arrêté), rendre la vidéo à
la main : `clip assign-owner <ton email> --video <N>` (N : vidéo du clip testé, `clip status`).

## Configuration

- `config/profiles/*.yaml` : un profil par compte ou campagne (modèle de style, plateformes, règles de sélection,
  hashtags et mentions imposés).
- `config/templates/*.yaml` : modèles de style des sous-titres.
- `config/platforms.yaml` : limites de chaque plateforme (sources en commentaire).
- `config/framing.yaml` : seuils de cadrage.
- `prompts/<étape>/vN.md` : prompts versionnés ; la version est enregistrée sur chaque résultat.

La configuration est relue et synchronisée en base à chaque démarrage du service `api`
(`docker compose restart api` après une modification).

## Tests

```bash
./scripts/test.sh             # sélectif : ne lance que ce que les fichiers modifiés justifient
./scripts/test.sh --tout      # tout (Python, site, e2e, puis Lighthouse) : à faire avant une fusion
./scripts/test.sh --dry-run   # affiche ce qui serait lancé et pourquoi (aussi --sans-e2e)
```

`scripts/check-deploy.sh` (lancé par `test.sh` quand un fichier de déploiement change ; `--images` construit aussi
les deux images de production) valide `compose.prod.yaml` et le Caddyfile. La CI GitHub Actions (`.github/workflows/ci.yml`)
lance les tests sur chaque Pull Request.

Le script compare à la branche `saas` (`BASE=main ./scripts/test.sh` pour une autre base) et aux fichiers non
commités. Code vidéo modifié (`clipfactory/pipeline/`, `clipfactory/media.py`, `config/templates|profiles|grades/`,
`config/framing.yaml`, `docker/`, tests marqués `video`) : Python complet + e2e complet. Sinon Python modifié :
`pytest -m "not video and not gpu"` ; `web/` modifié : `npm test`, `tsc --noEmit` et e2e sans le marqueur `video` ;
API, comptes ou base modifiés (`clipfactory/api/`, `accounts.py`, `usernames.py`, `db/`, `migrations/`) :
en plus, tout `tests/api/` (vidéo comprise) ; documentation seule : rien. Il s'arrête au premier échec.

Le marqueur `video` signale les tests lents qui décodent, analysent, composent ou rendent de la vidéo ou de
l'audio (ffmpeg, OpenCV) ; `-m "not video and not gpu"` les saute (côté e2e : le test de l'éditeur qui lance un vrai rendu,
via `E2E_PYTEST_ARGS='-m "not video"'`). Les tests purs (API, base, file de tâches, config, calculs de plan)
restent rapides.

```bash
docker compose run --rm test pytest -q                 # sans GPU
docker compose run --rm test-gpu pytest -m gpu -q -s   # GPU, avec les fixtures locales de data/fixtures
```

Les tests GPU utilisent des extraits locaux non versionnés : `data/fixtures/fr_short.mp4` (35 s en français,
textes incrustés) et `data/fixtures/vlog_pullup.mp4` (75 s, deux personnes puis tractions), en H.264.
Ne pas lancer les deux suites en même temps : elles partagent la base `clip_test`.

## Branches

- `main` : version stable du produit (site Clipy, API, workers et ligne de commande `clip`). Mise à jour uniquement
  en fusionnant `develop` quand une version est prête.
- `develop` : branche d'intégration. Chaque chantier part d'une branche `feat/…` (ou `fix/…`) tirée de `develop` et y
  revient par une Pull Request, après `./scripts/test.sh --tout`.

## Performances mesurées

Mesures réelles du 30 septembre 2026 (RTX 5070, 8 cœurs, WSL2), **sur l'extrait de 35 s**
`data/fixtures/fr_short.mp4` avec un seul clip de 22 s et un cerveau simulé (temps du cerveau exclus) :
test de bout en bout `tests/e2e` et pile complète (`clip status 1`).

| Étape | Test de bout en bout | Pile complète |
|---|---|---|
| ingest | 0,1 s | 0,3 s |
| transcribe (large-v3, chargement du modèle compris) | 38,9 s | 40,4 s |
| refine | 0,1 s | 0,1 s |
| analyze (clip de 22 s) | 50,8 s | 44,2 s |
| render (x264, clip de 22 s) | 15,9 s | 12,0 s |
| qa | 3,5 s | 6,6 s |
| **total** | **109 s** | **104 s** |

Les durées doublent ou triplent quand le GPU est partagé avec une autre application (mesuré : analyze 204 à
226 s) ; dans ce cas, un profilage d'analyze attribuait 196 s sur 235 s à la lecture de texte incrusté
(RapidOCR sur CPU, 116 appels pour 22 s).

**Mesure sur une vidéo de 30 minutes (critère ≤ 900 s) : pas encore faite**, elle demande le vrai cerveau
(jeton `CLAUDE_CODE_OAUTH_TOKEN`). À relever avec `clip status <id>` et à reporter ici, étape par étape.

## Licence

MIT, voir [LICENSE](LICENSE).
