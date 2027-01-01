#!/bin/bash
# Démarrage sur Mac par double-clic : moteur de conteneurs, base, console et tableau de bord.
set -euo pipefail
# shellcheck source=/dev/null
. "$(dirname "$0")/mac.sh"

start_engine
docker compose up -d --wait db console dashboard
open http://localhost:8765 http://localhost:8766
