# Page d'accueil, comptes utilisateurs et backoffice — conception

Date : 2026-10-02 · Branche : `feat/comptes-backoffice` (tirée de `saas`, à fusionner dans `saas`)

## 1. Intention

Avoir un **aperçu concret du produit SaaS** : une page d'accueil publique qui présente l'outil, l'inscription et
la connexion, puis un backoffice qui affiche **tes clips déjà produits en local** (`data/videos/…`) et mène à
l'éditeur. Ce n'est pas encore le lancement : pas de paiement, pas de crédits décomptés, pas d'import depuis le
site, tout tourne en local sous Docker.

Ce que l'utilisateur a choisi :
- inscription ouverte ; chaque clip appartient à un compte ; les clips existants sont rattachés à son compte, un
  nouveau compte voit un backoffice vide ;
- page d'accueil « vitrine + inscription » (démo avec de vrais clips, tarifs indicatifs, pas de paiement) ;
- backoffice « clips + détail » (grille par vidéo source, page de détail avec lecture, téléchargement, textes à
  copier, lien vers l'éditeur) ;
- comptes gérés par l'API FastAPI (approche 1), pas de service externe.

Critères de réussite :
1. Un visiteur voit la page d'accueil, crée un compte, arrive sur un backoffice vide.
2. Le propriétaire se connecte, voit ses clips regroupés par vidéo, ouvre un détail, lit/télécharge le MP4,
   copie les textes, ouvre l'éditeur.
3. Aucun clip, fichier ou route de l'éditeur n'est accessible sans session, ni avec le compte de quelqu'un
   d'autre ; la ligne de commande `clip` continue de fonctionner.

Hors périmètre : réinitialisation du mot de passe par e-mail, vérification de l'e-mail, connexion Google,
paiement et crédits, import de vidéo depuis le site, suppression de compte, rôles multiples.

## 2. Architecture

- **API FastAPI** : source de vérité des comptes et des sessions ; vérifie la propriété à chaque requête.
- **Next.js (`web/`)** : pages publiques et pages connectées ; le navigateur parle à l'API via le relais
  `/backend/*` déjà en place (même origine, cookie transmis). Les pages connectées vérifient la session côté
  serveur en appelant `GET {API_URL}/auth/me` avec le cookie de la requête.
- **Ligne de commande** : appelle l'API avec un jeton d'administration.

### Pages

| Chemin | Accès | Contenu |
|---|---|---|
| `/` | public | page d'accueil (§4) |
| `/inscription`, `/connexion` | public ; connecté → redirigé vers `/app` | formulaires (§5) |
| `/app` | connecté | grille des clips par vidéo source (§6) |
| `/app/clips/[id]` | connecté, propriétaire | détail d'un clip (§6) |
| `/clips/[id]/edit` | connecté, propriétaire | éditeur existant |

Non connecté sur une page réservée → redirection vers `/connexion?suite=<chemin>` ; après connexion, retour sur
`suite` (seulement un chemin interne commençant par `/`, jamais une URL externe). La page `/` actuelle (saisie
d'un numéro de clip) est remplacée par la page d'accueil.

## 3. Données

Migration Alembic (après `9b2f6c1d4e70`) :

- **`app_user`** : `id`, `email` (texte, unique, stocké en minuscules et sans espaces autour), `password_hash`
  (argon2id, bibliothèque `argon2-cffi`), `created_at`.
- **`user_session`** : `id`, `user_id` (FK `app_user`, cascade), `token_hash` (SHA-256 hexadécimal du jeton,
  unique), `created_at`, `expires_at`.
- **`login_attempt`** : `id`, `email`, `at` (horodatage) — pour la limite de tentatives.
- **`video.owner_id`** : FK nullable vers `app_user` (suppression du compte → `SET NULL`). Un clip appartient au
  propriétaire de sa vidéo ; une vidéo sans propriétaire n'est visible par aucun compte.

Commande `clip assign-owner <email> [--video ID ...]` : rattache au compte toutes les vidéos sans propriétaire
(ou seulement celles indiquées). Elle passe par une route d'administration.

## 4. Page d'accueil `/`

Style sombre et nerveux (esprit TikTok), responsive (téléphone d'abord, gouttière 16 px, pas de défilement
horizontal). Sections :
1. **Accroche** : « Tes vidéos longues → des clips prêts à poster, en quasi illimité », boutons « Créer un
   compte » (→ `/inscription`) et « Voir la démo » (ancre vers la démo). Si connecté : « Ouvrir mes clips ».
2. **Démo** : 3 vrais clips 9:16 en lecture muette, en boucle, son au clic. Les clips montrés sont listés dans
   `config/landing.yaml` (`demo_clips: [ids]`) ; ce fichier est lu par l'API, qui sert leur MP4 et une miniature
   sans session via `GET /landing/clips` (liste) et `GET /landing/clips/{id}/video` (refus 404 pour tout id hors
   liste). Liste vide ou clip sans rendu → section masquée.
3. **Comment ça marche** en 3 étapes : colle un lien (YouTube, rediff Twitch) ou importe un fichier → l'IA choisit
   les meilleurs moments, cadre et sous-titre → retouche dans l'éditeur si tu veux et télécharge.
4. **Points forts** : cadrage sur l'orateur, sous-titres animés, éditeur avec timeline, règles de campagne
   (marqué « bientôt »).
5. **Tarifs indicatifs** : « 1 crédit = 1 minute de vidéo source, retouches gratuites » ; 3 formules d'exemple
   marquées « bêta », chiffres provisoires définis dans `config/landing.yaml` (`plans: [{name, price_eur,
   credits}]`) ; boutons → `/inscription`. Aucun paiement.
6. **Pied de page** : nom du produit, année.

Le nom du produit affiché est un réglage (`product_name` dans `config/landing.yaml`, défaut « ClipFactory »).

## 5. Inscription et connexion

- Champs : e-mail, mot de passe (8 caractères minimum, 128 maximum). Validation côté client et côté API.
- Inscription réussie → session ouverte, redirection vers `/app`.
- Erreurs affichées sous le formulaire : « Cet e-mail est déjà utilisé », « Mot de passe trop court (8
  caractères minimum) », « E-mail ou mot de passe incorrect » (même message pour un e-mail inconnu et un mauvais
  mot de passe), « Trop de tentatives, réessaie dans quelques minutes » (429).
- Déconnexion depuis la barre du backoffice → session supprimée, retour à `/`.

## 6. Backoffice

**Barre du haut** (toutes les pages `/app/*`) : nom du produit (lien `/app`), « Mes clips », e-mail du compte,
« Se déconnecter ».

**`/app`** : les vidéos sources du compte, plus récentes d'abord. Pour chacune : titre, chaîne, durée, nombre de
clips, puis la grille de ses clips. Carte d'un clip : miniature, titre (titre TikTok des métadonnées, sinon
l'idée de titre du moment), durée, état (« à revoir », « prêt », « rendu en cours », « échec »), badge
« retouché » si le clip a un montage. Clic → détail. Compte sans vidéo : « Aucun clip pour l'instant —
l'import arrive bientôt ».

**`/app/clips/[id]`** :
- à gauche, le lecteur 9:16 du rendu et « Télécharger le MP4 » ; sans rendu, un encadré « Pas encore de rendu »
  à la place ;
- à droite, « Modifier dans l'éditeur » (→ `/clips/[id]/edit`), puis pour chaque plateforme disponible
  (TikTok, Shorts, Reels) le titre, la description et les hashtags, chacun avec un bouton « Copier » (retour
  visuel « Copié ») ; enfin la note du contrôle qualité et l'accroche du moment ;
- clip inexistant ou d'un autre compte → page 404.

**Miniatures** : `GET /clips/{id}/thumb.jpg` extrait par ffmpeg l'image à 1 s du rendu (480 px de large), mise en
cache dans le dossier du clip (`thumb.jpg`, régénérée si le rendu est plus récent) ; sans rendu → 404 et la carte
affiche un fond neutre.

## 7. API

Nouvelles routes :

| Route | Accès | Rôle |
|---|---|---|
| `POST /auth/signup` `{email, password}` | public | crée le compte, ouvre la session (201) ; 409 e-mail pris ; 422 invalide |
| `POST /auth/login` `{email, password}` | public | ouvre la session (200) ; 401 ; 429 |
| `POST /auth/logout` | session | supprime la session (204) |
| `GET /auth/me` | session | `{id, email}` ; 401 sinon |
| `GET /me/videos` | session | vidéos du compte avec leurs clips (données de la grille) |
| `GET /me/clips/{id}` | propriétaire | détail : clip, métadonnées par plateforme, note, accroche, présence du rendu, montage oui/non |
| `GET /clips/{id}/thumb.jpg` | propriétaire | miniature |
| `GET /landing` | public | `product_name`, `plans`, clips de démo (id, titre, durée) |
| `GET /landing/clips/{id}/video` | public, liste de démo | MP4 du clip de démo |
| `POST /admin/assign-owner` | admin | rattachement des vidéos (commande `assign-owner`) |

Accès des routes existantes :
- **propriétaire** : `GET /clips/{id}/render`, `GET /clips/{id}/qa.png`, et toutes les routes de l'éditeur
  (`/clips/{id}/editor`, `/videos/{id}/source`, `/clips/{id}/montage*`, `/clips/{id}/assets/*`) ;
- **public** : `GET /fonts` (polices des sous-titres, aucune donnée privée) ;
- **admin** : `POST /videos`, `GET /videos`, `GET /videos/{id}`, `GET /clips`, `GET /clips/{id}`,
  `PATCH /clips/{id}`, `POST /clips/{id}/rerender`, `POST /clips/{id}/regen-meta`, `GET /tasks`,
  `POST /tasks/{id}/retry`.

Règles :
- **Session** : cookie `cf_session`, jeton de 32 octets aléatoires (`secrets.token_urlsafe`), seul son SHA-256
  est en base ; `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` si le réglage `cookie_secure` est vrai (faux en
  local) ; durée 30 jours. Session expirée → 401 et ligne supprimée.
- **Propriétaire** : la ressource appartient au compte de la session, sinon **404** (on ne révèle pas
  l'existence) ; sans session → **401**.
- **Admin** : en-tête `X-Admin-Token` égal au réglage `admin_token` (`CF_ADMIN_TOKEN` dans `.env`, comparaison à
  temps constant) ; réglage vide → routes admin refusées (403). Une session utilisateur ne donne jamais accès aux
  routes admin. La ligne de commande envoie l'en-tête automatiquement.
- **Origine** : toute requête qui modifie des données (POST, PUT, PATCH, DELETE) avec une session doit porter un
  en-tête `Origin` présent dans le réglage `allowed_origins` (défaut `http://localhost:3010,http://127.0.0.1:3010,
  http://web:3000`) ; sinon 403. Les requêtes admin (jeton) ne sont pas concernées.
- **Limite de tentatives** : au plus 10 échecs de connexion par e-mail sur 15 minutes (table `login_attempt`) ;
  au-delà → 429 sans vérifier le mot de passe. Une connexion réussie efface les échecs de cet e-mail.
- Le relais `/backend` reste tel quel : la protection est entièrement côté API.

## 8. Côté Next.js

- `web/src/lib/session.ts` (serveur) : `getUser()` appelle `GET {API_URL}/auth/me` en transmettant le cookie ;
  `requireUser(path)` redirige vers `/connexion?suite=…` si absent.
- Les pages `/app/*` et `/clips/[id]/edit` utilisent `requireUser` ; `/connexion` et `/inscription` redirigent
  vers `/app` si connecté.
- Les formulaires appellent `/backend/auth/*` depuis le navigateur (le cookie posé par l'API passe par le relais),
  puis naviguent.
- Le client de l'éditeur gère un 401 (session expirée) en renvoyant vers `/connexion?suite=…`.

## 9. Erreurs

- API injoignable depuis une page serveur → page d'erreur « Service indisponible, réessaie dans un instant ».
- Fichier de rendu manquant sur le disque alors que la base dit qu'il existe → détail affiche « Pas encore de
  rendu », téléchargement 404.
- `config/landing.yaml` absent ou invalide → valeurs par défaut (aucun clip de démo, formules par défaut) et un
  avertissement dans les journaux de l'API.

## 10. Tests

- **Python** : inscription (succès, e-mail pris, invalide, e-mail normalisé), connexion (succès, mauvais mot de
  passe, inconnu, 429 après 10 échecs, remise à zéro après succès), déconnexion, session expirée ; pour chaque
  route réservée : 401 sans session, 404 avec un autre compte, 200 avec le propriétaire ; routes admin : 403 sans
  jeton, avec session seule, jeton vide ; contrôle d'origine ; `/landing` et refus d'un clip hors liste ;
  miniature (création et cache) ; `assign-owner` ; migration aller-retour. Les tests existants de l'API et de
  l'éditeur sont adaptés (session ou jeton admin).
- **Vitest** : formulaires (validation, messages d'erreur), carte de clip, bouton « Copier ».
- **e2e Playwright** (`web/e2e/`) : inscription d'un compte neuf → backoffice vide ; connexion au compte
  propriétaire → grille → détail → éditeur ; déconnexion → l'éditeur renvoie à la connexion. Le test e2e
  existant de l'éditeur se connecte d'abord (compte créé par le test et rattaché au clip via la route admin, puis
  rendu au propriétaire d'origine au nettoyage).

## 11. Mise en route

README : créer son compte sur http://localhost:3010/inscription, puis `clip assign-owner <email>`
(alias `docker compose exec api clip`) pour récupérer les clips existants ; renseigner `CF_ADMIN_TOKEN` dans `.env`.
