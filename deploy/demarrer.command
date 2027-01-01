#!/bin/bash
# Démarrage sur Mac par double-clic : moteur de conteneurs, base, console et tableau de bord.
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:/usr/local/bin:/opt/homebrew/bin:$PATH"
trap 'echo; echo "Le démarrage a échoué. Copiez le message ci-dessus pour demander de l'"'"'aide."' ERR

if ! docker info > /dev/null 2>&1; then
  if command -v colima > /dev/null; then
    colima start
  else
    echo "Ouvrez Docker, attendez qu'il soit prêt, puis recommencez."
    exit 1
  fi
fi
docker compose up -d --wait db console dashboard
open http://localhost:8765 http://localhost:8766
echo
echo "Prêt. Vous pouvez fermer cette fenêtre."
