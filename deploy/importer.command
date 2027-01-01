#!/bin/bash
# Import sur Mac par double-clic : choisir l'export, l'importer, puis comparer les soldes.
set -euo pipefail
# shellcheck source=/dev/null
. "$(dirname "$0")/mac.sh"

echo "Choisissez l'export de Trade Republic dans la fenêtre qui s'ouvre."
if ! file="$(osascript -e 'activate' -e 'POSIX path of (choose file with prompt "Export de Trade Republic (fichier .csv)")')"; then
  echo "Aucun fichier choisi : rien n'a changé."
  exit 0
fi
start_engine
docker compose run --rm -T import - --portfolio principal --create-if-missing < "$file"
echo
echo "Ouvrez maintenant l'application Trade Republic sur votre téléphone."
code=0
docker compose run --rm portfolio review --portfolio principal || code=$?
# 3 : terminé, mais il reste un écart ou une question.
if [ "$code" = 3 ]; then
  echo "L'import est fait, le contrôle reste à finir. Relancez ce fichier pour le reprendre."
elif [ "$code" != 0 ]; then
  exit "$code"
fi
