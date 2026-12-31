"""Profils de risque, propositions, verdicts et états, tous en ajout seul.

Une proposition ne se modifie donc jamais, quel que soit son état. La base revérifie les
transitions : le code n'est pas le seul rempart.
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

TABLES = {
    "risk_profile": """
        version     INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        status      TEXT NOT NULL CHECK (status IN ('PLACEHOLDER', 'CONFIRMED')),
        limits      JSONB NOT NULL,
        recorded_at TIMESTAMPTZ NOT NULL
    """,
    "proposal": """
        id              UUID PRIMARY KEY,
        portfolio_id    UUID NOT NULL REFERENCES portfolio,
        instrument_id   UUID NOT NULL REFERENCES instrument,
        account         TEXT NOT NULL CHECK (account <> ''),
        mode            TEXT NOT NULL CHECK (mode IN ('PAPER', 'REAL')),
        side            TEXT NOT NULL CHECK (side IN ('BUY', 'SELL')),
        quantity        NUMERIC(38, 18) NOT NULL CHECK (quantity > 0),
        order_type      TEXT NOT NULL CHECK (order_type = 'LIMIT'),
        limit_price     NUMERIC(38, 18) NOT NULL CHECK (limit_price > 0),
        max_amount      NUMERIC(20, 8) NOT NULL CHECK (max_amount > 0),
        estimated_costs NUMERIC(20, 8) NOT NULL CHECK (estimated_costs >= 0),
        currency        TEXT NOT NULL CHECK (currency = 'EUR'),
        valid_until     TIMESTAMPTZ NOT NULL,
        justification   JSONB NOT NULL,
        created_by      TEXT NOT NULL CHECK (created_by <> ''),
        created_at      TIMESTAMPTZ NOT NULL,
        supersedes_id   UUID UNIQUE REFERENCES proposal,
        digest          TEXT NOT NULL UNIQUE CHECK (digest ~ '^[0-9a-f]{64}$'),
        CHECK (valid_until > created_at)
    """,
    "risk_verdict": """
        id              UUID PRIMARY KEY,
        proposal_id     UUID NOT NULL REFERENCES proposal,
        profile_version INTEGER NOT NULL REFERENCES risk_profile,
        accepted        BOOLEAN NOT NULL,
        results         JSONB NOT NULL,
        evaluated_at    TIMESTAMPTZ NOT NULL
    """,
    "proposal_event": """
        proposal_id UUID NOT NULL REFERENCES proposal,
        sequence    INTEGER NOT NULL,
        state       TEXT NOT NULL,
        actor       TEXT NOT NULL CHECK (actor <> ''),
        reason      TEXT NOT NULL CHECK (reason <> ''),
        occurred_at TIMESTAMPTZ NOT NULL,
        PRIMARY KEY (proposal_id, sequence)
    """,
}


def upgrade() -> None:
    for name, columns in TABLES.items():
        op.execute(f"CREATE TABLE {name} ({columns})")
        op.execute(f"""
            CREATE TRIGGER {name}_no_change BEFORE UPDATE OR DELETE OR TRUNCATE ON {name}
            FOR EACH STATEMENT EXECUTE FUNCTION append_only()
        """)
    op.execute("CREATE INDEX risk_verdict_proposal ON risk_verdict (proposal_id)")
    # Deux transitions simultanées visent le même numéro : la clé primaire n'en garde qu'une.
    op.execute("""
        CREATE FUNCTION proposal_event_check() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
        DECLARE
            last_sequence INTEGER;
            last_state TEXT;
            step TEXT;
        BEGIN
            SELECT e.sequence, e.state INTO last_sequence, last_state
              FROM public.proposal_event e WHERE e.proposal_id = NEW.proposal_id
             ORDER BY e.sequence DESC LIMIT 1;
            step := coalesce(last_state, '') || '>' || NEW.state;
            IF NEW.sequence <> coalesce(last_sequence, 0) + 1 OR step <> ALL (ARRAY[
                '>DRAFT',
                'DRAFT>PENDING_APPROVAL', 'DRAFT>REJECTED', 'DRAFT>CANCELLED',
                'PENDING_APPROVAL>APPROVED', 'PENDING_APPROVAL>REJECTED',
                'PENDING_APPROVAL>EXPIRED', 'PENDING_APPROVAL>CANCELLED',
                'APPROVED>EXECUTED', 'APPROVED>EXPIRED', 'APPROVED>CANCELLED', 'APPROVED>FAILED'
            ]) THEN
                RAISE EXCEPTION 'proposal_event : transition interdite';
            END IF;
            IF NEW.state = 'APPROVED' THEN
                -- Sera remplacé avec la console : une signature valide sera alors exigée.
                RAISE EXCEPTION 'proposal_event : aucune approbation possible sans signature';
            END IF;
            IF NEW.state = 'PENDING_APPROVAL' AND NOT EXISTS (
                SELECT 1 FROM public.risk_verdict v
                  JOIN public.proposal p ON p.id = v.proposal_id
                  JOIN public.risk_profile r ON r.version = v.profile_version
                 WHERE v.proposal_id = NEW.proposal_id AND v.accepted
                   AND (p.mode = 'PAPER' OR r.status = 'CONFIRMED')
            ) THEN
                RAISE EXCEPTION 'proposal_event : aucun verdict de risque favorable';
            END IF;
            IF NEW.state = 'EXPIRED' AND NEW.occurred_at < (
                SELECT p.valid_until FROM public.proposal p WHERE p.id = NEW.proposal_id
            ) THEN
                RAISE EXCEPTION 'proposal_event : proposition encore valable';
            END IF;
            RETURN NEW;
        END $$
    """)
    op.execute("""
        CREATE TRIGGER proposal_event_transition BEFORE INSERT ON proposal_event
        FOR EACH ROW EXECUTE FUNCTION proposal_event_check()
    """)
    names = ", ".join(TABLES)
    op.execute(f"GRANT SELECT ON {names} TO ta_read, ta_propose, ta_approve, ta_worker")
    # Le compte des agents propose ; seul celui de l'utilisateur fixe les limites.
    op.execute("GRANT INSERT ON risk_profile TO ta_approve")
    op.execute("GRANT INSERT ON proposal TO ta_propose")
    op.execute("GRANT INSERT ON risk_verdict TO ta_propose, ta_approve")
    op.execute("GRANT INSERT ON proposal_event TO ta_propose, ta_approve, ta_worker")


def downgrade() -> None:
    raise NotImplementedError("L'historique ne se supprime pas : restaurer une sauvegarde.")
