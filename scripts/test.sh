#!/usr/bin/env bash
# Tests sélectifs : ne lance que ce que les fichiers modifiés justifient (les tests vidéo sont lents).
#   ./scripts/test.sh              sélectif (modifs depuis la base + non commitées)
#   ./scripts/test.sh --tout       tout, Lighthouse compris (avant une fusion)
#   ./scripts/test.sh --sans-e2e   sans e2e ni Lighthouse
#   ./scripts/test.sh --dry-run    affiche le plan sans rien lancer
# BASE=main ./scripts/test.sh règle la branche de base (défaut : develop).
# CHANGED_FILES="a b" court-circuite le calcul git (un fichier par ligne ou séparés par des espaces).
set -uo pipefail
cd "$(dirname "$0")/.."

TOUT=0; SANS_E2E=0; DRY=0
for a in "$@"; do
  case "$a" in
    --tout) TOUT=1 ;;
    --sans-e2e) SANS_E2E=1 ;;
    --dry-run) DRY=1 ;;
    -h|--help) sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Option inconnue : $a (voir --help)" >&2; exit 2 ;;
  esac
done

BASE="${BASE:-develop}"

if [ -n "${CHANGED_FILES+x}" ]; then
  FILES=$(printf '%s\n' $CHANGED_FILES)
else
  MB=$(git merge-base "$BASE" HEAD 2>/dev/null) || { echo "Base introuvable : $BASE" >&2; exit 2; }
  FILES=$({ git diff --name-only "$MB"...HEAD; git diff --name-only HEAD; git ls-files --others --exclude-standard; } | sort -u)
fi
FILES=$(printf '%s\n' "$FILES" | sed '/^$/d')

PY=none      # none | fast | full
WEB=0
E2E=none     # none | novideo | full
WHY_PY=""; WHY_WEB=""; WHY_E2E=""
API=0; WHY_API=""
API_RE='^(clipfactory/api/|clipfactory/(accounts|usernames|credits|billing|urls|ratelimit|mailer|site_links|legal|notifications|alerts|account_deletion)\.py$|clipfactory/db/|clipfactory/migrations/)'
DEPLOY_RE='^(compose\.prod\.yaml$|compose\.gpu\.yaml$|\.env\.gpu\.example$|deploy/|\.github/|docker/[a-z]+\.prod\.Dockerfile$|\.env\.prod\.example$|scripts/check-deploy\.sh$)'
DEPLOY=0; WHY_DEPLOY=""
VIDEO_RE='^(clipfactory/pipeline/|clipfactory/blobstore\.py$|clipfactory/workspace\.py$|clipfactory/storage\.py$|clipfactory/media\.py$|config/templates/|config/profiles/|config/grades/|config/framing\.yaml$|docker/|tests/helpers\.py$)'

while IFS= read -r f; do
  [ -z "$f" ] && continue
  if [[ "$f" =~ $VIDEO_RE ]]; then
    PY=full; E2E=full; WHY_PY="code vidéo modifié ($f)"; WHY_E2E="$WHY_PY"
  elif [[ "$f" == tests/*.py && -f "$f" ]] && grep -q "mark\.video" "$f"; then
    PY=full; E2E=full; WHY_PY="test marqué vidéo modifié ($f)"; WHY_E2E="$WHY_PY"
  elif [[ "$f" == web/e2e/*.py && -f "$f" ]] && grep -q "mark\.video" "$f"; then
    E2E=full; WHY_E2E="test e2e marqué vidéo modifié ($f)"
  fi
done <<< "$FILES"

while IFS= read -r f; do
  if [[ "$f" =~ $DEPLOY_RE ]]; then DEPLOY=1; WHY_DEPLOY="fichier de déploiement modifié ($f)"; fi
  if [[ "$f" =~ $API_RE ]]; then API=1; WHY_API="API/comptes/base modifiés ($f) : tests d'accès toujours lancés"; fi
  case "$f" in
    ""|*.md|docs/*) ;;
    web/e2e/*) [ "$E2E" = none ] && { E2E=novideo; WHY_E2E="e2e modifié ($f), sans le test de rendu vidéo"; } ;;
    web/*) WEB=1; WHY_WEB="web/ modifié ($f)"
           [ "$E2E" = none ] && { E2E=novideo; WHY_E2E="web/ modifié ($f), sans le test de rendu vidéo"; } ;;
    *) if [ "$PY" = none ]; then PY=fast; WHY_PY="Python/config modifié ($f), sans code vidéo"; fi ;;
  esac
done <<< "$FILES"

if [ "$TOUT" = 1 ]; then
  PY=full; WEB=1; E2E=full
  WHY_PY="--tout"; WHY_WEB="--tout"; WHY_E2E="--tout"
  DEPLOY=1; WHY_DEPLOY="--tout"
fi
[ "$PY" = full ] && API=0
if [ "$SANS_E2E" = 1 ]; then E2E=none; fi

STEPS=()   # "libellé|pourquoi|commande"
case "$PY" in
  full) STEPS+=("Python complet|$WHY_PY|docker compose run --rm test pytest -q") ;;
  fast) if [ "$API" = 1 ]; then IGN=" --ignore=tests/api"; else IGN=""; fi
        STEPS+=("Python sans vidéo|$WHY_PY|docker compose run --rm test pytest -q -m \"not video and not gpu\"$IGN") ;;
esac
if [ "$API" = 1 ]; then
  STEPS+=("API complète (vidéo comprise)|$WHY_API|docker compose run --rm test pytest -q tests/api")
fi
if [ "$WEB" = 1 ]; then
  STEPS+=("Site : tests unitaires|$WHY_WEB|docker compose run --rm web npm test")
  STEPS+=("Site : types|$WHY_WEB|docker compose run --rm web npx tsc --noEmit")
fi
if [ "$DEPLOY" = 1 ]; then
  STEPS+=("Déploiement : compose.prod.yaml, compose.gpu.yaml et Caddyfile|$WHY_DEPLOY|./scripts/check-deploy.sh")
fi
case "$E2E" in
  full) STEPS+=("e2e complet|$WHY_E2E|docker compose --profile tools run --rm e2e") ;;
  novideo) STEPS+=("e2e sans rendu vidéo|$WHY_E2E|E2E_PYTEST_ARGS='-m \"not video\"' docker compose --profile tools run --rm e2e") ;;
esac
if [ "$TOUT" = 1 ] && [ "$SANS_E2E" = 0 ]; then
  STEPS+=("Lighthouse (après l'e2e, jamais en parallèle)|--tout|docker compose --profile tools run --rm lighthouse")
fi

echo "Base : $BASE — $(printf '%s\n' "$FILES" | sed '/^$/d' | wc -l | tr -d ' ') fichier(s) modifié(s)"
if [ "${#STEPS[@]}" -eq 0 ]; then
  echo "Rien à lancer : seule la documentation (ou rien) a changé."
  exit 0
fi

n=0
for s in "${STEPS[@]}"; do
  IFS='|' read -r label why cmd <<< "$s"
  n=$((n + 1))
  echo "[$n/${#STEPS[@]}] $label — pourquoi : $why"
  echo "    \$ $cmd"
done
[ "$DRY" = 1 ] && { echo "(--dry-run : rien n'a été lancé)"; exit 0; }

for s in "${STEPS[@]}"; do
  IFS='|' read -r label why cmd <<< "$s"
  echo; echo "=== $label ==="
  eval "$cmd" || { rc=$?; echo "ÉCHEC : $label (code $rc). Arrêt." >&2; exit "$rc"; }
done
echo; echo "Tout est passé."
