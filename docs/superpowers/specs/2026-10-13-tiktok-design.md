# Publication sur TikTok — design

Décidé avec l'utilisateur le 2026-10-13. App TikTok « Clipy SaaS » (Login Kit + Content Posting API), en sandbox
jusqu'à l'audit : publications privées, comptes de test seulement.

## But

Un utilisateur connecte son compte TikTok et publie un clip rendu, directement (Direct Post) ou en brouillon (boîte de
réception TikTok), tout de suite ou à une date programmée. Le parcours sert aussi de démonstration pour l'audit TikTok.

## Décisions

- Un compte TikTok par utilisateur, base prévue pour plusieurs (contrainte unique `(user_id, platform)` à retirer).
- Programmation dès la première version : 5 min à 30 jours.
- Accès : réglage à chaud `tiktok_access` (`app_setting`) : liste d'identifiants de comptes, ou `all`. Vide au départ ;
  `clip tiktok acces --ajouter <e-mail>` / `--tous` / `--retirer <e-mail>`.
- Envoi du fichier par le serveur (FILE_UPLOAD) : le domaine de R2 n'est pas vérifiable chez TikTok.
- Les publications ont leur table et leur boucle dans le worker-io, hors de la file `task` (une publication programmée
  ne bloque pas les déploiements).

## Connexion (OAuth 2, Login Kit v2)

- `GET /backend/tiktok/start` → `https://www.tiktok.com/v2/auth/authorize/` (scopes `user.info.basic,video.upload,
  video.publish`), `state` dans un cookie signé (10 min), comme la connexion Google.
- `GET /backend/tiktok/callback` → `POST https://open.tiktokapis.com/v2/oauth/token/` (code), puis
  `GET /v2/user/info/?fields=open_id,avatar_url,display_name` ; retour aux paramètres avec `?tiktok=ok|erreur`.
- Jeton d'accès (24 h) renouvelé avant usage (`grant_type=refresh_token`) ; renouvellement refusé → `status=reconnect`.
- Déconnexion : `POST /v2/oauth/revoke/` puis suppression du compte (les publications passées restent, sans jetons).
- Jetons chiffrés (Fernet) avec `CF_TOKEN_KEY`.
- Identifiants : `CF_TIKTOK_CLIENT_KEY`, `CF_TIKTOK_CLIENT_SECRET` (ou `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET`).

## Données

- `social_account` : `user_id`, `platform`, `external_id` (open_id), `display_name`, `avatar_url`, `access_token`,
  `refresh_token` (chiffrés), `access_expires_at`, `refresh_expires_at`, `scopes`, `status` (`ok`|`reconnect`),
  dates.
- `social_post` : `clip_id`, `account_id` (null si le compte est déconnecté), `user_id`, `mode` (`direct`|`draft`),
  `caption`, `privacy`, `allow_comment`, `allow_duet`, `allow_stitch`, `brand_organic`, `brand_content`,
  `scheduled_at`, `state` (`scheduled`, `sending`, `processing`, `published`, `inbox`, `failed`, `cancelled`),
  `attempts`, `publish_id`, `post_id`, `error`, `locked_until`, `created_at`, `updated_at`.

## Écran de publication (règles TikTok)

Bouton « Publier sur TikTok » sur un clip prêt (fiche du clip, éditeur). Fenêtre : compte (avatar, nom, lus par
`creator_info`), aperçu, légende (description + hashtags TikTok du clip, 2 200 caractères), confidentialité sans défaut
parmi `privacy_level_options`, commentaires / duo / collage (désactivés si le compte les coupe), contenu commercial
(« Ta marque », « Contenu de marque » ; contenu de marque jamais privé ; texte d'accord TikTok), maintenant ou
programmé, « Publier » (désactivé tant que la confidentialité n'est pas choisie) et « Envoyer en brouillon ».

Contrôles serveur : clip prêt avec rendu, durée ≤ `max_video_post_duration_sec`, compte `ok`, une seule publication
active (`scheduled|sending|processing`) par clip et compte.

## Envoi (boucle `social.loop` du worker-io)

1. Publication due (`scheduled_at ≤ maintenant`, état `scheduled`) réservée (`FOR UPDATE SKIP LOCKED`, `sending`,
   bail de 10 min). Direct : `creator_info` relu (confidentialité toujours permise).
2. Init (`/v2/post/publish/video/init/` ou `/v2/post/publish/inbox/video/init/`, FILE_UPLOAD), `publish_id` enregistré.
3. Rendu téléchargé de R2, envoyé par morceaux (un seul jusqu'à 64 Mo, sinon 10 Mo et le dernier absorbe le reste).
4. `processing` : état lu toutes les 15 s (`/v2/post/publish/status/fetch/`) → `published` (`PUBLISH_COMPLETE`),
   `inbox` (`SEND_TO_USER_INBOX`), `failed` (`FAILED`, raison) ; au-delà d'une heure : `failed`.
5. Échec réseau ou TikTok 5xx : nouvel essai (3 au plus, à 1 puis 5 min). Bail expiré (redémarrage) : `publish_id`
   connu → état relu ; inconnu → nouvel essai.
6. Échec définitif d'une publication programmée : e-mail `tiktok_failed`.

## Hors périmètre

Plusieurs comptes par utilisateur, photos, statistiques des publications.

## Tests

Unitaires : chiffrement, morceaux, client TikTok (réponses simulées), routes (connexion, accès, contrôles, annulation),
boucle (envoi, reprise, échecs, programmation). Site : fenêtre (règles TikTok), puces d'état. Réel : sandbox TikTok
avec le compte de test (vidéo privée).
