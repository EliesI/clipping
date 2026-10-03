#!/usr/bin/env bash
# Met la production à jour depuis le PC, par SSH (images construites par GitHub Actions à chaque fusion sur main) :
#   ./scripts/deploy.sh <sha>       commit précis (SHA court accepté, résolu par git) — sert aussi au retour arrière
#   ./scripts/deploy.sh latest      dernière image de main
# Réglages : CLIPY_SSH (défaut clipy@clipy.fr), CLIPY_DIR (/srv/clipy), CLIPY_DOMAIN (www.clipy.fr, adresse de vérification).
# DEPLOY_DRY_RUN=1 : affiche ce qui serait fait, sans rien envoyer.
set -euo pipefail
cd "$(dirname "$0")/.."
usage() { sed -n '2,7p' "$0" | sed 's/^# \{0,1\}//'; }
[ $# -eq 1 ] || { usage >&2; exit 2; }
case "$1" in
  -h|--help) usage; exit 0 ;;
  latest) TAG=latest ;;
  *) if [[ "$1" =~ ^[0-9a-f]{7,40}$ ]] && TAG=$(git rev-parse --verify --quiet "$1^{commit}"); then :
     else echo "étiquette invalide ou commit inconnu : $1" >&2; usage >&2; exit 2; fi ;;
esac
SSH="${CLIPY_SSH:-clipy@clipy.fr}"
DIR="${CLIPY_DIR:-/srv/clipy}"
DOMAIN="${CLIPY_DOMAIN:-www.clipy.fr}"
run() { if [ "${DEPLOY_DRY_RUN:-0}" = 1 ]; then echo "[essai] $*"; else "$@"; fi; }

echo "Déploiement de $TAG sur $SSH:$DIR"
run scp -q compose.prod.yaml "$SSH:$DIR/compose.prod.yaml"
run scp -q deploy/Caddyfile "$SSH:$DIR/Caddyfile"
run scp -q scripts/restore.sh "$SSH:$DIR/restore.sh"
if [ "${DEPLOY_DRY_RUN:-0}" = 1 ]; then
  echo "[essai] ssh $SSH TAG=$TAG DIR=$DIR DOMAIN=$DOMAIN bash -s < scripts/deploy-remote.sh"
  exit 0
fi
ssh "$SSH" "chmod +x '$DIR/restore.sh' && TAG='$TAG' DIR='$DIR' DOMAIN='$DOMAIN' bash -s" < scripts/deploy-remote.sh
