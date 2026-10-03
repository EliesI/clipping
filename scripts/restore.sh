#!/usr/bin/env bash
# Restauration d'une sauvegarde de la base, à lancer sur le VPS dans /srv/clipy (deploy.sh y copie ce script).
#   ./restore.sh AAAA-MM-JJ               vérification : restaure dans la base jetable clip_restore_check,
#                                         affiche le nombre de comptes, vidéos et clips, puis la supprime
#   ./restore.sh AAAA-MM-JJ --production  remplace la base de production (api, web, worker-io et backup arrêtés
#                                         pendant l'opération ; une sauvegarde « prerestore » est faite avant)
#   ./restore.sh --liste                  sauvegardes disponibles
set -euo pipefail
usage() { sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; }
case "${1:-}" in
  ""|-h|--help) usage; exit 0 ;;
  --liste) exec docker compose run --rm -T backup python -m clipfactory.backup list ;;
esac
DATE="$1"; MODE="${2:-}"
[[ "$DATE" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || { usage >&2; exit 2; }
psql() { docker compose exec -T db psql -v ON_ERROR_STOP=1 -U clip -d postgres -c "$1"; }
bk() { docker compose run --rm -T backup python -m clipfactory.backup "$@"; }

if [ "$MODE" = "--production" ]; then
  read -r -p "Remplacer la base de production par la sauvegarde du $DATE ? Taper « oui » : " ok
  [ "$ok" = "oui" ] || { echo "Abandon."; exit 1; }
  bk run --label prerestore
  docker compose stop api web worker-io backup
  psql "DROP DATABASE IF EXISTS clip WITH (FORCE)"
  psql "CREATE DATABASE clip OWNER clip"
  bk restore "$DATE" --database clip --production
  docker compose up -d api web worker-io backup
  echo "Base de production restaurée depuis la sauvegarde du $DATE."
  exit 0
fi
[ -z "$MODE" ] || { usage >&2; exit 2; }
psql "DROP DATABASE IF EXISTS clip_restore_check WITH (FORCE)"
psql "CREATE DATABASE clip_restore_check OWNER clip"
bk restore "$DATE" --database clip_restore_check
docker compose exec -T db psql -U clip -d clip_restore_check -c \
  "SELECT (SELECT count(*) FROM app_user) AS comptes, (SELECT count(*) FROM video) AS videos, (SELECT count(*) FROM clip) AS clips"
psql "DROP DATABASE clip_restore_check WITH (FORCE)"
echo "Vérification réussie : la sauvegarde du $DATE se restaure."
