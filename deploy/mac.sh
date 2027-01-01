# shellcheck shell=bash
# Commun aux fichiers .command, qui le chargent après « set -euo pipefail ».
cd "$(dirname "${BASH_SOURCE[0]}")/.." || exit 1
export PATH="$HOME/.local/bin:/usr/local/bin:/opt/homebrew/bin:$PATH"

finish() {
  local code=$?
  echo
  if [ "$code" = 0 ]; then
    echo "Terminé. Vous pouvez fermer cette fenêtre."
  else
    echo "L'opération s'est arrêtée avant la fin. Le message est ci-dessus."
    echo "Pour demander de l'aide, copiez-le sans vos montants."
  fi
}
trap finish EXIT

start_engine() {
  if docker info > /dev/null 2>&1; then return; fi
  if command -v colima > /dev/null; then
    colima start
  else
    echo "Ouvrez Docker, attendez qu'il soit prêt, puis recommencez."
    exit 1
  fi
}
