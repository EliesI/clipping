#!/usr/bin/env bash
# Partie de deploy.sh exécutée sur le VPS : images, sauvegarde, migrations, redémarrage, vérification.
# Variables : TAG (SHA complet ou latest), DIR (/srv/clipy), DOMAIN (clipy.fr). Ne pas lancer à la main.
set -euo pipefail
: "${TAG:?}" "${DIR:?}" "${DOMAIN:?}"
TRIES="${CLIPY_HEALTH_TRIES:-30}"
DELAY="${CLIPY_HEALTH_DELAY:-2}"
REGISTRY="${CLIPY_REGISTRY:-ghcr.io/eliesi}"
cd "$DIR"
PREV=$(head -n 1 DEPLOYED 2>/dev/null || true)
FILES=(-f compose.prod.yaml)
COMPOSE_FILE_VALUE="compose.prod.yaml"
if [ -f compose.tunnel.yaml ]; then FILES+=(-f compose.tunnel.yaml); COMPOSE_FILE_VALUE+=":compose.tunnel.yaml"; fi
dc() { CLIPY_TAG="$TAG" docker compose "${FILES[@]}" "$@"; }

echo "→ images $TAG"
dc pull --quiet api web
if [ "$TAG" = latest ]; then
  TAG=$(docker image inspect --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' \
        "$REGISTRY/clipy-api:latest")
  [[ "$TAG" =~ ^[0-9a-f]{40}$ ]] || { echo "révision de l'image latest illisible : $TAG" >&2; exit 1; }
  echo "  latest = $TAG"
  dc pull --quiet api web
fi
echo "→ base et proxy"
dc up -d db caddy
echo "→ sauvegarde avant migration"
dc run --rm -T backup python -m clipfactory.backup run --label predeploy
echo "→ migrations"
dc run --rm -T migrate
echo "→ redémarrage"
dc up -d --remove-orphans api web worker-io backup caddy
dc exec -T caddy caddy reload --config /etc/caddy/Caddyfile --adapter caddyfile
echo "→ vérification de /health"
ok=0
for _ in $(seq "$TRIES"); do
  if dc exec -T api curl -fsS http://localhost:8000/health >/dev/null \
     && curl -fsS "https://$DOMAIN/backend/health" >/dev/null; then ok=1; break; fi
  sleep "$DELAY"
done
if [ "$ok" != 1 ]; then
  echo "ÉCHEC : /health ne répond pas après la mise à jour vers $TAG." >&2
  echo "Journaux : docker compose logs --since 10m api web" >&2
  if [ -n "$PREV" ]; then echo "Retour à la version précédente : ./scripts/deploy.sh $PREV" >&2; fi
  exit 1
fi
printf '%s\n%s\n' "$TAG" "$PREV" > DEPLOYED
printf 'CLIPY_TAG=%s\nCOMPOSE_FILE=%s\n' "$TAG" "$COMPOSE_FILE_VALUE" > .env
echo "Production à jour : $TAG (précédente : ${PREV:-aucune})."
