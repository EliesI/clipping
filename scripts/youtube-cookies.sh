#!/usr/bin/env bash
# Pose les cookies YouTube (secrets/yt-cookies.txt, compte Google dédié) dans .env.prod du VPS, sans les afficher,
# puis recrée api et worker-io pour qu'ils les lisent. Usage : ./scripts/youtube-cookies.sh [fichier]
set -euo pipefail
FILE="${1:-secrets/yt-cookies.txt}"
SSH="${CLIPY_SSH:-clipy@76.13.4.171}"
head -1 "$FILE" | grep -q "Netscape HTTP Cookie File" || { echo "$FILE n'est pas un cookies.txt (format Netscape)"; exit 1; }
grep -q "SAPISID" "$FILE" || { echo "$FILE ne contient pas de session Google connectée (SAPISID absent)"; exit 1; }
B64=$(base64 -w0 "$FILE")
printf '%s' "$B64" | ssh "$SSH" 'set -e; cd /srv/clipy; B=$(cat); cp .env.prod ".env.prod.bak-$(date +%Y%m%d-%H%M%S)"
  grep -v "^CF_YOUTUBE_COOKIES_B64=" .env.prod > .env.prod.new || true
  printf "CF_YOUTUBE_COOKIES_B64=%s\n" "$B" >> .env.prod.new
  chmod 600 .env.prod.new && mv .env.prod.new .env.prod
  docker compose --env-file .env --env-file .env.prod -f compose.prod.yaml up -d --no-deps api worker-io </dev/null >/dev/null 2>&1
  echo "cookies YouTube posés ($(printf %s "$B" | wc -c) caractères), api et worker-io relancés"'
echo "Contrôle : docker compose exec api clip youtube check (sur le VPS)"
