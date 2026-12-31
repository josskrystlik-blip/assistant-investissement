"""Journal d'audit en ajout seul.

Les comptes SQL viennent de deploy/postgres/roles.sql : une migration ne crée pas de compte.
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("REVOKE ALL ON SCHEMA public FROM PUBLIC")
    op.execute("GRANT USAGE ON SCHEMA public TO ta_read, ta_propose, ta_approve, ta_worker")
    op.execute("""
        CREATE TABLE audit_log (
            sequence      BIGINT PRIMARY KEY CHECK (sequence > 0),
            occurred_at   TIMESTAMPTZ NOT NULL,
            actor         TEXT NOT NULL CHECK (actor <> ''),
            action        TEXT NOT NULL CHECK (action <> ''),
            payload       JSONB NOT NULL,
            previous_hash TEXT NOT NULL CHECK (previous_hash ~ '^[0-9a-f]{64}$'),
            entry_hash    TEXT NOT NULL UNIQUE CHECK (entry_hash ~ '^[0-9a-f]{64}$')
        )
    """)
    op.execute("""
        CREATE FUNCTION audit_log_check_link() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
        DECLARE
            last_sequence BIGINT;
            last_hash TEXT;
        BEGIN
            SELECT a.sequence, a.entry_hash INTO last_sequence, last_hash
              FROM public.audit_log a ORDER BY a.sequence DESC LIMIT 1;
            IF NEW.sequence <> coalesce(last_sequence, 0) + 1
               OR NEW.previous_hash <> coalesce(last_hash, repeat('0', 64)) THEN
                RAISE EXCEPTION 'audit_log : maillon invalide';
            END IF;
            RETURN NEW;
        END $$
    """)
    op.execute("""
        CREATE FUNCTION audit_log_append_only() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog AS $$
        BEGIN
            RAISE EXCEPTION 'audit_log : ajout seul';
        END $$
    """)
    op.execute("""
        CREATE TRIGGER audit_log_link BEFORE INSERT ON audit_log
        FOR EACH ROW EXECUTE FUNCTION audit_log_check_link()
    """)
    op.execute("""
        CREATE TRIGGER audit_log_no_change BEFORE UPDATE OR DELETE OR TRUNCATE ON audit_log
        FOR EACH STATEMENT EXECUTE FUNCTION audit_log_append_only()
    """)
    op.execute("GRANT INSERT ON audit_log TO ta_propose, ta_approve, ta_worker")
    # Le compte des agents ne lit que ce qui sert à chaîner, pas le contenu du journal.
    op.execute("GRANT SELECT (sequence, entry_hash) ON audit_log TO ta_propose")
    op.execute("GRANT SELECT ON audit_log TO ta_approve, ta_worker")


def downgrade() -> None:
    raise NotImplementedError("Le journal d'audit ne se supprime pas : restaurer une sauvegarde.")
