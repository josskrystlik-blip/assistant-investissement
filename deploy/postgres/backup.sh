#!/bin/bash
# Exécuté dans le conteneur « backup » par deploy/backup.sh et deploy/restore.sh.
# dump : base vers un fichier chiffré (sortie standard). check et restore : l'inverse (entrée standard).
set -euo pipefail
umask 077
export GNUPGHOME=/tmp/gnupg PGHOST=db PGUSER=ta_admin PGDATABASE=trading_assistant
PGPASSWORD="$(tr -d '\r\n' < /run/secrets/ta_admin)"
export PGPASSWORD
phrase=/run/secrets/backup_passphrase
[ "$(tr -d '\r\n' < "$phrase" | wc -c)" -ge 24 ] || { echo "Phrase de sauvegarde absente ou trop courte." >&2; exit 1; }
mkdir -p "$GNUPGHOME"
crypt() { gpg --batch --quiet --pinentry-mode loopback --passphrase-file "$phrase" "$@"; }

# Le contenu est déchiffré en entier, en mémoire, avant d'être lu : gpg ne signale un fichier
# abîmé ou modifié qu'à la fin.
open() {
  crypt --decrypt > /tmp/dump || { echo "Fichier abîmé, modifié, ou phrase différente : rien n'est restauré." >&2; exit 1; }
  pg_restore --file=/dev/null /tmp/dump
}

case "${1:-}" in
  dump)
    pg_dump --format=custom | crypt --symmetric --cipher-algo AES256 --s2k-digest-algo SHA512 --s2k-count 65011712
    ;;
  check)
    open
    ;;
  restore)
    open
    found="$(psql -XAtc "SELECT count(*) FROM pg_class WHERE relnamespace = 'public'::regnamespace")"
    [ "$found" = 0 ] || { echo "La base contient déjà des données : rien n'est écrasé. Voir docs/OPERATIONS.md." >&2; exit 1; }
    pg_restore --dbname="$PGDATABASE" --single-transaction --exit-on-error /tmp/dump
    ;;
  *)
    echo "Usage : dump, check ou restore" >&2
    exit 2
    ;;
esac
