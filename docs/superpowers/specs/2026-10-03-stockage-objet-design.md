# D1 — Stockage objet (RustFS en local, Cloudflare R2 en staging/production) — conception

Date : 2026-10-03 · Branche : `feat/stockage-objet` (tirée de `develop`, PR vers `develop`)

## 1. Intention

Premier chantier du socle SaaS (D). Les fichiers (vidéos sources, transcriptions, plans, rendus, miniatures,
sous-titres, éléments importés) quittent le dossier local `data/` pour un **stockage objet compatible S3** :
- **RustFS** (conteneur Docker ; remplace MinIO, qui n'est plus distribué. Le service Compose garde le nom `minio`) pour le développement local et les tests automatiques ;
- **Cloudflare R2**, bucket `clipy-staging`, pour les vrais essais (accessible depuis RunPod au chantier D2) ;
- un bucket de production (ex. `clipy-prod`) sera créé au chantier D4 (un bucket et une clé par environnement).

C'est le prérequis du calcul distant (D2 : RunPod n'a pas de disque partagé) et de la mise en ligne (D4).

Décisions de l'utilisateur :
- RustFS en local + R2 staging (les tests ne touchent jamais le bucket R2) ;
- conservation : **source 30 jours, clips 90 jours** ;
- migration des 4 vidéos / 17 clips / montages existants **vers RustFS** ; `data/` reste en sauvegarde ;
- approche : **stockage objet comme référence + copie de travail locale** dans les workers ; le serveur ne garde
  rien durablement, le navigateur lit les fichiers directement dans le stockage par liens signés.

Critères de réussite :
1. Une vidéo ajoutée (lien ou fichier) traverse tout le pipeline (ingestion → contrôle qualité) avec RustFS, sans
   aucun fichier durable sur le disque local hormis les dossiers de travail temporaires et le cache borné.
2. Le site lit et télécharge les clips, l'éditeur charge la source et affiche l'aperçu, depuis le stockage
   (liens signés), avec les mêmes droits qu'aujourd'hui.
3. Les données existantes sont migrées dans RustFS et tout fonctionne comme avant (clips, montages, éditeur).
4. Le même code fonctionne sur R2 staging en changeant seulement la configuration (vérification manuelle).
5. La conservation 30 j / 90 j est appliquée ; aucune vidéo de debug n'est produite par défaut.

Hors périmètre : RunPod (D2), crédits/paiement (D3), production (D4), envoi direct navigateur → R2 (plus tard).

## 2. Configuration

Réglages (`clipfactory/settings.py`, préfixe `CF_`) :

| Réglage | Défaut | Rôle |
|---|---|---|
| `CF_S3_ENDPOINT` | `http://minio:9000` | point d'accès S3 (RustFS en local ; `https://<compte>.r2.cloudflarestorage.com` pour R2) |
| `CF_S3_PUBLIC_ENDPOINT` | `http://localhost:9000` | point d'accès utilisé dans les **liens signés** donnés au navigateur (RustFS : l'adresse vue depuis le navigateur ; R2 : identique à `CF_S3_ENDPOINT`) |
| `CF_S3_BUCKET` | `clipy-dev` | bucket |
| `CF_S3_REGION` | `us-east-1` | région de signature (RustFS l'accepte sans réglage ; R2 : `auto`, dans `.env.staging`) |
| `CF_S3_ACCESS_KEY_ID` / `CF_S3_SECRET_ACCESS_KEY` | identifiants RustFS de dev | identifiants (ceux de R2 jamais commités : dans `.env.staging`) |
| `CF_SIGNED_URL_TTL_S` | `14400` | durée de validité des liens signés (4 h : après une redirection, le lecteur vidéo redemande des morceaux à l'adresse signée tant que la page reste ouverte) |
| `CF_WORK_DIR` | `/tmp/clipfactory/work` | dossiers de travail des tâches |
| `CF_CACHE_DIR` | `/tmp/clipfactory/cache` | cache des gros fichiers téléchargés |
| `CF_CACHE_MAX_GB` | `20` | taille maximale du cache (éviction des plus anciens) |
| `CF_MIN_FREE_GB` | `5` | espace libre minimal pour lancer une tâche (sinon tâche reportée) |
| `CF_SOURCE_RETENTION_DAYS` | `30` | conservation de la source et de la transcription |
| `CF_CLIP_RETENTION_DAYS` | `90` | conservation des fichiers d'un clip après son dernier rendu |
| `CF_DEBUG_VIDEOS` | `false` | vidéos de debug (ancien défaut `true`) |
| `CF_PRODUCT_SLUG` | `clipy` | préfixe du nom des fichiers téléchargés |

`CF_RETENTION_DAYS` (ancien) est remplacé par `CF_SOURCE_RETENTION_DAYS` ; `.env.example` et README à jour.

**Environnements** : en local, **rien à mettre dans `.env`** pour le stockage — les identifiants RustFS de
développement sont définis dans `compose.yaml` (non secrets, limités au conteneur). Les identifiants R2 ne vont
**jamais** dans `.env` (sinon le local écrirait dans R2) mais dans **`.env.staging`** (ignoré par git, modèle
`.env.staging.example` commité), lu seulement en mode staging : Compose ajoute aux conteneurs le fichier désigné
par `CF_EXTRA_ENV_FILE` (`CF_EXTRA_ENV_FILE=.env.staging docker compose up -d …`) ; les variables du conteneur
priment sur `.env`. La commande exacte est documentée dans le README.

## 3. Module de stockage (`clipfactory/blobstore.py`)

Seul endroit qui parle au stockage (boto3, client S3 configuré par les réglages ; signature v4 ; adressage par
chemin pour RustFS). Interface :

```python
put_file(key: str, path: Path, content_type: str | None = None) -> None
put_bytes(key: str, data: bytes, content_type: str | None = None) -> None
get_file(key: str, dest: Path) -> None            # écrit de façon atomique
get_bytes(key: str) -> bytes
exists(key: str) -> bool
stat(key: str) -> ObjectInfo | None               # taille, etag, date
delete(key: str) -> None
delete_prefix(prefix: str) -> int                 # nombre d'objets supprimés
list_keys(prefix: str) -> Iterator[str]
signed_url(key: str, *, download_name: str | None = None, content_type: str | None = None,
           internal: bool = False) -> str
ensure_bucket() -> None                           # crée le bucket s'il manque (serveur local)
set_cors() -> None / set_expiration(days: int) -> None   # règles du bucket (R2)
```

- `signed_url` utilise `CF_S3_PUBLIC_ENDPOINT` (avec `internal=True` : `CF_S3_ENDPOINT`, pour ffmpeg dans l'API) ; avec `download_name`, force le téléchargement
  (`Content-Disposition: attachment; filename="…"`).
- Erreurs : `StorageUnavailable` (réseau, 5xx du stockage — passagère, la tâche est réessayée ; l'API répond 503)
  et `StorageNotFound` (objet absent — 404 côté API).

Clés (`clipfactory/storage.py` remplace les chemins par des fonctions de clés) :

```
videos/<vidéo>/source.mp4
videos/<vidéo>/transcript.json
videos/<vidéo>/speakers.npy                      (empreintes des orateurs, calculées une fois par vidéo)
videos/<vidéo>/clips/<clip>/plan.json
videos/<vidéo>/clips/<clip>/renders/<modèle>.mp4
videos/<vidéo>/clips/<clip>/subs-<modèle>.ass
videos/<vidéo>/clips/<clip>/qa.png
videos/<vidéo>/clips/<clip>/thumb.jpg
videos/<vidéo>/clips/<clip>/assets/<fichier importé>
videos/<vidéo>/clips/<clip>/debug-<modèle>.mp4   (seulement si CF_DEBUG_VIDEOS)
```

## 4. Dossier de travail et cache (`clipfactory/workspace.py`)

- `with workspace(task) as ws:` crée `CF_WORK_DIR/<id tâche>/`, supprimé à la sortie (succès ou échec).
- `ws.fetch(key) -> Path` : donne un chemin local du fichier ; les gros fichiers (sources, rendus, éléments
  importés) passent par le **cache** (`CF_CACHE_DIR`, clé + etag ; éviction LRU au-delà de `CF_CACHE_MAX_GB` ;
  écriture atomique ; verrou de fichier pour deux tâches du même worker), les petits sont copiés dans le dossier
  de travail.
- `ws.publish(path, key)` : envoie un résultat dans le stockage (écriture complète puis visible ; jamais d'objet à
  moitié écrit).
- Garde-fou : avant de lancer une tâche, si l'espace libre du disque de travail < `CF_MIN_FREE_GB`, la tâche est
  reportée (erreur passagère, nouvelle tentative plus tard) avec un message clair dans les journaux.
- Toutes les étapes du pipeline (ingestion, transcription, sélection, métadonnées, affinage, analyse, rendu,
  contrôle qualité, nettoyage) lisent et écrivent via `workspace`/`blobstore` ; plus aucune lecture de
  `data/videos/…`.
- Ingestion : téléchargement (yt-dlp) ou fichier de `data/inbox/` dans le dossier de travail, puis `publish` vers
  `videos/<id>/source.mp4` ; le fichier de l'inbox est supprimé après un envoi réussi.

## 5. Base de données

- `render.path` et `clip.plan_path` contiennent des **clés** (ex. `videos/3/clips/13/renders/classic.mp4`) au lieu
  de chemins absolus. Migration Alembic : convertit les valeurs existantes (retire le préfixe `.../data/` ou le
  `data_dir` connu) ; réversible (préfixe `CF_DATA_DIR`).
- Nouvelle colonne `clip.files_expired_at` (nullable) posée par le nettoyage quand les fichiers d'un clip sont
  supprimés ; `video.source_expired_at` (nullable) idem pour la source.
- `render.created_at` devient la date du **dernier** rendu (mise à jour à chaque rendu) : base du délai de 90 jours.

## 6. API et site

- Les routes qui renvoient aujourd'hui un fichier (`/clips/{id}/render`, `/clips/{id}/thumb.jpg`,
  `/clips/{id}/qa.png`, `/videos/{id}/source`, `/clips/{id}/assets/{name}`, `/landing/clips/{id}/video`) gardent
  **les mêmes contrôles d'accès** puis répondent **307 vers un lien signé** (`signed_url`) ; le téléchargement
  d'un rendu (`/clips/{id}/render?download=1`, utilisé par les boutons « Télécharger ») force le nom
  `clipy-clip-<id>.mp4` (`CF_PRODUCT_SLUG`) ; sans `download`, le lien est lu en ligne.
- Miniature : générée à la demande comme aujourd'hui (ffmpeg lit le début du rendu par un lien signé interne, sans
  le télécharger en entier), envoyée dans le stockage puis servie par lien signé ; régénérée si le rendu est plus
  récent (date de l'objet).
- Envoi d'éléments importés : passe toujours par l'API (vérification du type et de la durée sur une copie de
  travail), puis `put_file`.
- Éditeur : la source est chargée en CORS (`<video crossorigin="anonymous">`) ; l'aperçu (canvas) dessine les
  images sans « canvas souillé » ; les fichiers importés affichés par l'aperçu sont aussi chargés en CORS
  (`crossOrigin = "anonymous"`, exigé par l'isolation COEP de la page). Règle CORS du bucket : `GET`/`HEAD` depuis
  **toute origine** (`*`) — une redirection de l'API vers le stockage fait envoyer `Origin: null` par le navigateur,
  et la protection vient des signatures, pas de CORS —, en-tête `Range` accepté, `Content-Length`/`Content-Range`/
  `Accept-Ranges`/`ETag` exposés. Local et R2 : `clip storage init` (au démarrage de Compose) pose la règle par l'API S3, sans erreur si la clé
  n'en a pas le droit ; sur R2 : `clip storage cors` qui l'applique par l'API S3 (si la clé le permet) ou affiche le JSON à coller dans Cloudflare.
- Fichier absent (expiré ou jamais produit) : 404 ; le site affiche « Pas encore de rendu » ou, si
  `files_expired_at`/`source_expired_at` est posé, « Clip expiré » / « Source expirée : retouche impossible »
  (clés FR et EN) ; source expirée : l'éditeur passe en lecture seule avec ce message ; clip expiré : le bouton
  « Modifier » disparaît et `/clips/{id}/editor` répond 410.
- Stockage injoignable : 503 « Stockage indisponible, réessaie dans un instant » ; le site l'affiche par sa page
  d'erreur existante.

## 7. Conservation et nettoyage

- Tâche `cleanup` (périodique, comme aujourd'hui) :
  - source + transcription supprimées quand `video.created_at` + `CF_SOURCE_RETENTION_DAYS` est dépassé
    (`video.source_expired_at` posé) ;
  - fichiers d'un clip (`videos/<v>/clips/<c>/`) supprimés quand la date du dernier rendu + `CF_CLIP_RETENTION_DAYS`
    est dépassée (`clip.files_expired_at` posé) ; la fiche du clip, ses textes et son montage restent en base.
- La tâche de nettoyage est le **seul mécanisme** pour `videos/` ; les clips de démo de la page d'accueil
  (`demo_clips` de `config/landing.yaml`) en sont exclus.
- Filet de sécurité : règle d'expiration du bucket (ex. 120 jours) limitée au préfixe `uploads/` (jamais `videos/`,
  sinon les démos disparaîtraient) ; appliquée par `clip storage lifecycle` si la clé le permet, sinon instructions ;
  non appliquée sur RustFS de test.

## 8. Docker Compose

- Service `minio` (image RustFS épinglée, volume `miniodata`, ports 127.0.0.1:9000 (S3) et 127.0.0.1:9001 (console)).
- Service `minio-init` (image de l'API, commande `clip storage init`) : crée le bucket s'il manque, puis s'arrête ;
  `api`/workers en dépendent.
- Tests : bucket `clipy-test` (`clipy-test-gpu` pour les tests GPU), créé par la fixture et **vidé avant chaque
  test** qui l'utilise ; la fixture refuse tout bucket qui ne commence pas par `clipy-test` ; aucune dépendance à R2.
- Tests de bout en bout et Lighthouse : un relais TCP dans leur conteneur renvoie `localhost:9000` (adresse des liens
  signés) vers le service `minio`.
- Le volume monté `./data` reste disponible pour `data/inbox/` et la migration.

## 9. Migration de l'existant

Commande `clip storage migrate [--dry-run]` (via une route admin ou exécutée dans le conteneur api) :
- copie `data/videos/**` vers les clés correspondantes (fichier déjà présent avec la même taille : non recopié →
  relançable) ;
- convertit les chemins de la base en clés (si la migration Alembic ne l'a pas déjà fait) ;
- vérifie que chaque clé référencée en base existe dans le stockage et liste les manquantes ;
- ne modifie pas `data/`. Ne copie pas les vidéos de debug existantes (option `--with-debug` pour les inclure).

## 10. Tests

- **blobstore** (sur RustFS de test) : envoi/lecture/existence/suppression, `delete_prefix`, `signed_url` valide
  (téléchargement réel par HTTP, en-tête `Content-Disposition` avec `download_name`, expiration), erreurs
  `StorageNotFound`/`StorageUnavailable` (point d'accès injoignable).
- **workspace** : nettoyage même en cas d'exception, cache (réutilisation, éviction au-delà de la taille,
  invalidation sur changement d'etag), garde-fou disque (tâche reportée), publication atomique.
- **Pipeline** : les tests existants passent sur RustFS (les fixtures écrivent dans le stockage au lieu de
  `data/`) ; un test de bout en bout ingestion → contrôle qualité vérifie qu'aucun fichier durable ne reste hors
  du cache et du stockage.
- **API** : chaque route de fichier → 307 vers un lien signé pour le propriétaire (le lien fonctionne), 404 autre
  compte, 401 sans session, 404 fichier absent, 503 stockage injoignable ; envoi d'éléments importés.
- **Nettoyage** : délais 30 j / 90 j (dates simulées), marqueurs `*_expired_at`, fiche du clip conservée.
- **Migration** : copie, relance sans recopie, conversion des chemins, liste des manquants ; migration Alembic
  aller-retour.
- **Site / e2e** : lecture et téléchargement d'un clip par lien signé ; l'éditeur charge la source depuis RustFS en
  CORS et affiche l'aperçu ; messages « Clip expiré » / « Source expirée » ; matrice et Lighthouse inchangés.
- **Vérification manuelle R2 staging** (après que l'utilisateur a mis sa clé dans `.env.staging`) : ajout d'une courte
  vidéo, clip, lecture et téléchargement depuis R2, règle CORS appliquée.

## Écarts constatés à la réalisation

- RustFS à la place de MinIO ; la règle CORS est posée par `clip storage init` (et non par une variable
  d'environnement), qui n'échoue pas si la clé R2 n'en a pas le droit (avertissement, `clip storage cors`).
- Filet d'expiration limité à `uploads/` ; clips de démo exclus du nettoyage.
