#!/usr/bin/env bash
# Restauration d'une sauvegarde de la base, à lancer sur le VPS dans /srv/clipy (deploy.sh y copie ce script).
#   ./restore.sh AAAA-MM-JJ|CLÉ           (CLÉ : db/clip-….dump, voir --liste, p. ex. une sauvegarde predeploy)
#                                         vérification : restaure dans la base jetable clip_restore_check,
#                                         affiche le nombre de comptes, vidéos et clips, puis la supprime
#   ./restore.sh AAAA-MM-JJ --production  remplace la base de production (api, web, worker-io et backup arrêtés
#                                         pendant l'opération ; une sauvegarde « prerestore » est faite avant)
#   ./restore.sh --liste                  sauvegardes disponibles
set -euo pipefail
usage() { sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; }
case "${1:-}" in
  ""|-h|--help) usage; exit 0 ;;
  --liste) exec docker compose run --rm -T backup python -m clipfactory.backup list ;;
esac
REF="$1"; MODE="${2:-}"
[[ "$REF" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ || "$REF" =~ ^db/clip-[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{6}Z(-[A-Za-z0-9_-]+)?\.dump$ ]] \
  || { usage >&2; exit 2; }
psql() { docker compose exec -T db psql -v ON_ERROR_STOP=1 -U clip -d postgres -c "$1"; }
bk() { docker compose run --rm -T backup python -m clipfactory.backup "$@"; }
# clé retenue AVANT toute sauvegarde « prerestore » (sinon la date du jour désignerait celle qu'on vient de prendre)
KEY=$(bk find "$REF" | tail -n 1 | tr -d '\r')
[[ "$KEY" =~ ^db/clip-.*\.dump$ ]] || { echo "Aucune sauvegarde trouvée pour $REF." >&2; exit 1; }

if [ "$MODE" = "--production" ]; then
  read -r -p "Remplacer la base de production par la sauvegarde $KEY ? Taper « oui » : " ok
  [ "$ok" = "oui" ] || { echo "Abandon."; exit 1; }
  bk run --label prerestore
  docker compose stop api web worker-io backup
  psql "DROP DATABASE IF EXISTS clip WITH (FORCE)"
  psql "CREATE DATABASE clip OWNER clip"
  bk restore "$KEY" --database clip --production
  docker compose up -d api web worker-io backup
  echo "Base de production restaurée depuis $KEY."
  exit 0
fi
[ -z "$MODE" ] || { usage >&2; exit 2; }
psql "DROP DATABASE IF EXISTS clip_restore_check WITH (FORCE)"
psql "CREATE DATABASE clip_restore_check OWNER clip"
bk restore "$KEY" --database clip_restore_check
docker compose exec -T db psql -U clip -d clip_restore_check -c \
  "SELECT (SELECT count(*) FROM app_user) AS comptes, (SELECT count(*) FROM video) AS videos, (SELECT count(*) FROM clip) AS clips"
psql "DROP DATABASE clip_restore_check WITH (FORCE)"
echo "Vérification réussie : la sauvegarde $KEY se restaure."
