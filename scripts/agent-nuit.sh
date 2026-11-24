#!/usr/bin/env bash
# Passe de l'agent, lancée depuis le PC (planificateur Windows, voir docs/agent.md) :
#   ./scripts/agent-nuit.sh             lance une passe (--sans-publier : accepté, sans effet)
#   ./scripts/agent-nuit.sh --arreter   arrête la passe en cours (récapitulatif envoyé)
# Démarre le worker GPU du PC, attend qu'il soit vu par la production, puis lance la passe sur le VPS par SSH. Le
# script rend la main aussitôt : la passe vit dans le worker-io du VPS, le worker du PC redémarre seul.
# Réglages : CLIPY_SSH (défaut clipy@76.13.4.171), CLIPY_DIR (/srv/clipy), AGENT_ATTENTE (secondes, défaut 300).
set -euo pipefail
cd "$(dirname "$0")/.."
SSH="${CLIPY_SSH:-clipy@76.13.4.171}"
DIR="${CLIPY_DIR:-/srv/clipy}"
ATTENTE="${AGENT_ATTENTE:-300}"
case "${1:-}" in "" | --sans-publier | --arreter) ;; *) echo "usage : $0 [--arreter]" >&2; exit 2 ;; esac
prod() { ssh -o BatchMode=yes "$SSH" "cd '$DIR' && docker compose -f compose.prod.yaml exec -T api $*"; }
if [ "${1:-}" = --arreter ]; then
  prod python -m clipfactory.agent arreter
  exit
fi

echo "Démarrage du worker GPU du PC"
docker compose -f compose.gpu.yaml up -d worker-gpu      # image reconstruite à la main après chaque déploiement
echo "Attente du worker côté production (${ATTENTE} s au plus)"
debut=$SECONDS
until prod clip gpu status 2>/dev/null | grep -x 'PC agent : actif' >/dev/null; do
  if [ $((SECONDS - debut)) -ge "$ATTENTE" ]; then
    echo "Le worker du PC n'est pas apparu en production après ${ATTENTE} s : passe annulée." >&2
    docker compose -f compose.gpu.yaml logs --tail 20 worker-gpu >&2 || true
    exit 1
  fi
  sleep 10
done
echo "Worker vu : lancement de la passe"
prod python -m clipfactory.agent lancer
