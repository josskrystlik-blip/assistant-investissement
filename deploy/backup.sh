#!/bin/bash
# Sauvegarde chiffrée de la base dans un dossier de votre choix. Ne supprime jamais rien.
set -euo pipefail
if [ $# != 1 ] || [ ! -d "$1" ]; then
  echo "Usage : deploy/backup.sh DOSSIER_EXISTANT" >&2
  exit 2
fi
folder="$(cd "$1" && pwd)"
cd "$(dirname "$0")/.."
umask 077
name="assistant-$(date -u +%Y%m%dT%H%M%SZ)"
part="$folder/.$name.partiel"
trap 'rm -f "$part"' EXIT

# Le repère du journal est relevé d'abord : la sauvegarde le contient donc forcément.
anchor="$(docker compose run --rm -T audit-verify)" || {
  echo "Journal d'audit refusé : aucune sauvegarde faite. Gardez les précédentes." >&2
  exit 1
}
docker compose run --rm -T backup dump > "$part"
docker compose run --rm -T backup check < "$part"
printf '%s\n' "$anchor" > "$folder/$name.repere"
mv "$part" "$folder/$name.gpg"
echo "Sauvegarde relue et complète : $folder/$name.gpg"
echo "Repère du journal : $anchor"
