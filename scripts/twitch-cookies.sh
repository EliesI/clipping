#!/usr/bin/env bash
# Pose les cookies Twitch (secrets/twitch-cookies.txt, compte abonné aux streamers de l'agent) sans les afficher :
# dans .env.prod du VPS (api et worker-io recréés) et dans .env.gpu du PC (worker-gpu à relancer). Ils ne servent
# qu'aux vidéos de l'agent, jamais à celles des clients. Usage : ./scripts/twitch-cookies.sh [fichier]
set -euo pipefail
FILE="${1:-secrets/twitch-cookies.txt}"
SSH="${CLIPY_SSH:-clipy@76.13.4.171}"
GPU_ENV="${CLIPY_GPU_ENV:-$(cd "$(dirname "$0")/.." && pwd)/.env.gpu}"
head -1 "$FILE" | grep "Netscape HTTP Cookie File" >/dev/null || { echo "$FILE n'est pas un cookies.txt (format Netscape)"; exit 1; }
awk -F'\t' '$1 ~ /twitch\.tv$/ && $6 == "auth-token" && $7 != "" {found=1} END {exit !found}' "$FILE" \
  || { echo "$FILE ne contient pas de session Twitch connectée (cookie auth-token de twitch.tv absent)"; exit 1; }
B64=$(base64 -w0 "$FILE")
printf '%s' "$B64" | ssh "$SSH" 'set -e; cd /srv/clipy; B=$(cat); cp .env.prod ".env.prod.bak-$(date +%Y%m%d-%H%M%S)"
  grep -v "^CF_TWITCH_COOKIES_B64=" .env.prod > .env.prod.new || true
  printf "CF_TWITCH_COOKIES_B64=%s\n" "$B" >> .env.prod.new
  chmod 600 .env.prod.new && mv .env.prod.new .env.prod
  docker compose --env-file .env --env-file .env.prod -f compose.prod.yaml up -d --no-deps api worker-io </dev/null >/dev/null 2>&1
  echo "cookies Twitch posés sur le VPS ($(printf %s "$B" | wc -c) caractères), api et worker-io relancés"'
# PC : même variable dans .env.gpu (sauvegarde d'abord, rien d'affiché)
touch "$GPU_ENV"
cp "$GPU_ENV" "$GPU_ENV.bak-$(date +%Y%m%d-%H%M%S)"
{ grep -v "^CF_TWITCH_COOKIES_B64=" "$GPU_ENV" || true; printf 'CF_TWITCH_COOKIES_B64=%s\n' "$B64"; } > "$GPU_ENV.new"
chmod 600 "$GPU_ENV.new" "$GPU_ENV".bak-* && mv "$GPU_ENV.new" "$GPU_ENV"
echo "cookies Twitch posés dans $GPU_ENV ; relancer le worker du PC : docker compose -f compose.gpu.yaml up -d worker-gpu"
