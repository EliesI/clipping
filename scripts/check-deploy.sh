#!/usr/bin/env bash
# Vérifie les fichiers de déploiement sans rien déployer : compose.prod.yaml et compose.gpu.yaml (docker compose
# config) et deploy/Caddyfile (caddy validate). --images : construit aussi les deux images de production.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
cp compose.prod.yaml "$tmp/compose.prod.yaml"
cp .env.prod.example "$tmp/.env.prod"
cp deploy/Caddyfile "$tmp/Caddyfile"
CLIPY_TAG=verification docker compose --project-directory "$tmp" --env-file "$tmp/.env.prod" -f "$tmp/compose.prod.yaml" config --quiet
echo "compose.prod.yaml : valide"
cp compose.gpu.yaml "$tmp/compose.gpu.yaml"
cp .env.gpu.example "$tmp/.env.gpu"
docker compose --project-directory "$tmp" -f "$tmp/compose.gpu.yaml" config --quiet
echo "compose.gpu.yaml : valide"
docker run --rm -e CLIPY_DOMAIN=clipy.fr -e ACME_EMAIL=verification@clipy.fr \
  -e CSP_STORAGE=https://verification.eu.r2.cloudflarestorage.com \
  -v "$PWD/deploy/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2.10.2 \
  caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
echo "Caddyfile : valide"
if [ "${1:-}" = "--images" ]; then
  docker build -f docker/api.prod.Dockerfile -t clipy-api:verification .
  docker build -f docker/web.prod.Dockerfile -t clipy-web:verification .
  echo "images : construites"
fi
