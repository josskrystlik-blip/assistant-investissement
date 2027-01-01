#!/bin/bash
# Mise à jour sur Mac par double-clic : sauvegarde, nouveau code, base, redémarrage. Données gardées.
set -euo pipefail
# shellcheck source=/dev/null
. "$(dirname "$0")/mac.sh"

# Dans une fonction : « git pull » peut remplacer ce fichier pendant qu'il s'exécute.
update() {
  local folder="$HOME/Sauvegardes assistant-investissement" code=0
  start_engine
  docker compose up -d --wait db
  mkdir -p "$folder"
  ./deploy/backup.sh "$folder"
  git pull --ff-only
  ./deploy/create-secrets.sh
  docker compose --profile tools build
  docker compose run --rm migrate
  docker compose up -d --wait console dashboard
  docker compose run --rm portfolio health || code=$?
  # 3 : tout est sain, mais un point demande votre attention.
  if [ "$code" != 0 ] && [ "$code" != 3 ]; then exit "$code"; fi
  echo
  echo "À jour. Sauvegarde dans « $folder » : copiez-la aussi hors de ce Mac."
  exit 0
}
update
