#!/bin/bash
# Crée les mots de passe manquants ; ne remplace jamais un fichier existant.
set -euo pipefail
cd "$(dirname "$0")/secrets"
# Le dossier n'est ouvert qu'à son propriétaire. Les fichiers restent lisibles à l'intérieur,
# car le compte des conteneurs n'est pas celui de l'utilisateur.
chmod 700 .
for name in postgres ta_admin ta_read ta_propose ta_approve ta_worker dashboard_code backup_passphrase; do
  [ -e "$name" ] && continue
  openssl rand -hex 32 > "$name"
  chmod 644 "$name"
done
# Clé du fournisseur de prix : à remplir par l'utilisateur (docs/PRICES_GUIDE.md).
if [ ! -e eodhd_token ]; then
  : > eodhd_token
  chmod 644 eodhd_token
fi
