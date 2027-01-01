#!/bin/bash
# Restaure une sauvegarde dans une base vide, puis la vérifie. Avec --essai, tout se passe dans une
# base temporaire, effacée à la fin : la vraie n'est pas touchée.
set -euo pipefail
usage() { echo "Usage : deploy/restore.sh [--essai] FICHIER.gpg" >&2; exit 2; }
refuse() { echo "VÉRIFICATION REFUSÉE : n'utilisez pas cette base. Voir docs/OPERATIONS.md." >&2; exit 1; }
compose=(docker compose)
if [ "${1:-}" = --essai ]; then
  compose+=(-p assistant-essai-restauration) # nom réservé à cet usage
  shift
fi
if [ $# != 1 ] || [ ! -f "$1" ]; then usage; fi
file="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
anchor_file="${file%.gpg}.repere"
[ -f "$anchor_file" ] || { echo "Repère absent : $anchor_file. Il accompagne chaque sauvegarde." >&2; exit 1; }
cd "$(dirname "$0")/.."
if [ "${#compose[@]}" -gt 2 ]; then
  cleanup() { "${compose[@]}" down --volumes --remove-orphans > /dev/null 2>&1; }
  trap cleanup EXIT
  cleanup
fi

"${compose[@]}" up -d --wait db
"${compose[@]}" run --rm -T backup restore < "$file"
"${compose[@]}" run --rm -T migrate
head="$("${compose[@]}" run --rm -T audit-verify --anchor "$(cat "$anchor_file")")" || refuse
"${compose[@]}" run --rm -T portfolio signatures-verify || refuse
echo "Journal d'audit : $head"
echo "Restauration réussie et vérifiée."
