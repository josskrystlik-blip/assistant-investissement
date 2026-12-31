#!/bin/bash
# Exécuté une seule fois par l'image PostgreSQL, à la création du volume.
set -euo pipefail
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f /opt/ta/roles.sql
for role in ta_admin ta_read ta_propose ta_approve ta_worker; do
  password="$(tr -d '\r\n' < "/run/secrets/${role}")"
  [ "${#password}" -ge 24 ] || { echo "Secret ${role} absent ou trop court" >&2; exit 1; }
  # Passage par l'entrée standard : le mot de passe n'apparaît pas dans la liste des processus.
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -q <<SQL
\set password \`tr -d '\r\n' < /run/secrets/${role}\`
ALTER ROLE ${role} LOGIN PASSWORD :'password';
SQL
done
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  -c "ALTER DATABASE \"$POSTGRES_DB\" OWNER TO ta_admin" \
  -c "REVOKE ALL ON DATABASE \"$POSTGRES_DB\" FROM PUBLIC" \
  -c "GRANT CONNECT ON DATABASE \"$POSTGRES_DB\" TO ta_read, ta_propose, ta_approve, ta_worker"
