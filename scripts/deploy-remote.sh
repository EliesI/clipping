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
ENVF=()
[ -f .env ] && ENVF+=(--env-file .env)
[ -f .env.prod ] && ENVF+=(--env-file .env.prod)       # CLIPY_DOMAIN, ACME_EMAIL, POSTGRES_* : lus pour caddy et db
# </dev/null : le script arrive par l'entrée standard (ssh … bash -s) ; sans cela, un `docker compose run`
# lirait la suite du script comme son entrée et l'exécution s'arrêterait là, sans erreur
dc() { CLIPY_TAG="$TAG" docker compose "${ENVF[@]}" "${FILES[@]}" "$@" </dev/null; }
# pont provisoire de D4 (PostgreSQL publié pour le worker GPU du PC) : retiré par D2, la base n'est plus exposée
if [ -f compose.tunnel.yaml ]; then
  echo "→ retrait du pont provisoire compose.tunnel.yaml (base de nouveau fermée)"
  rm -f compose.tunnel.yaml
  dc up -d --wait db
fi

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
dc up -d --wait db
dc up -d caddy
# base des statistiques de visite (Umami), créée une fois
dc exec -T db sh -c "psql -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -tAc \"select 1 from pg_database where datname = 'umami'\" | grep -q 1 || createdb -U \"\$POSTGRES_USER\" umami"
echo "→ sauvegarde avant migration"
dc run --rm -T backup python -m clipfactory.backup run --label predeploy
echo "→ migrations"
rev=$(dc exec -T db psql -U clip -d clip -tAc "select version_num from alembic_version" 2>/dev/null | tr -d '[:space:]' || true)
if [ -n "$rev" ] && ! dc run --rm -T migrate alembic history -r "$rev:" >/dev/null 2>&1; then
  echo "AVERTISSEMENT : la base est à la révision $rev, inconnue de cette image (retour arrière) : migration sautée." >&2
else
  dc run --rm -T migrate
fi
echo "→ redémarrage"
old_io=$(dc ps -q worker-io || true)
dc up -d --remove-orphans api web backup caddy umami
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
# relais du worker-io : le nouveau démarre à côté de l'ancien et prend les tâches suivantes ; l'ancien (SIGTERM)
# finit ses tâches en cours puis s'arrête, en arrière-plan (1 h au plus) : le déploiement n'attend pas
if [ -n "$old_io" ]; then
  echo "→ relais du worker-io"
  n=$(echo "$old_io" | wc -w)
  dc up -d --no-deps --no-recreate --scale worker-io=$((n + 1)) worker-io
  for id in $old_io; do
    setsid nohup sh -c "docker stop -t 3600 $id >/dev/null; docker rm $id >/dev/null" >/dev/null 2>&1 </dev/null &
  done
  echo "  ancien worker-io : arrêt en cours, il finit ses tâches (docker ps pour suivre)"
else
  dc up -d --no-deps worker-io
fi
# release GPU : le point d'accès RunPod passe sur l'image GPU du même commit (échec signalé, déploiement du VPS gardé)
echo "→ release GPU"
dc exec -T api python -m clipfactory.gpu_release "$REGISTRY/clipy-gpu:$TAG" \
  || echo "AVERTISSEMENT : release GPU à faire à la main (console RunPod, New Release) : $REGISTRY/clipy-gpu:$TAG" >&2
printf '%s\n%s\n' "$TAG" "$PREV" > DEPLOYED
printf 'CLIPY_TAG=%s\nCOMPOSE_FILE=%s\n' "$TAG" "$COMPOSE_FILE_VALUE" > .env
# caddy et db ne reçoivent plus .env.prod : leurs variables passent par .env (interpolation de compose.prod.yaml)
[ -f .env.prod ] && grep -E '^(CLIPY_DOMAIN|ACME_EMAIL|POSTGRES_USER|POSTGRES_PASSWORD|POSTGRES_DB)=' .env.prod >> .env || true
echo "Production à jour : $TAG (précédente : ${PREV:-aucune})."
