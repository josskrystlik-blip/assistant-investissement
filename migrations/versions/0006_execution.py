"""Exécutions simulées ou constatées et rapprochement avec l'export, en ajout seul.

Aucune ligne d'ici ne provoque un ordre : elles décrivent ce qui s'est passé.
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

TABLES = {
    # La clé primaire interdit une double exécution ; elle exige aussi une approbation signée.
    "execution": """
        proposal_id UUID PRIMARY KEY REFERENCES approval (proposal_id),
        evidence    TEXT NOT NULL CHECK (evidence IN ('SIMULATED', 'DECLARED', 'RECONCILED')),
        quantity    NUMERIC(38, 18) NOT NULL CHECK (quantity > 0),
        price       NUMERIC(38, 18) NOT NULL CHECK (price > 0),
        costs       NUMERIC(20, 8) NOT NULL CHECK (costs >= 0),
        executed_at TIMESTAMPTZ NOT NULL,
        recorded_at TIMESTAMPTZ NOT NULL CHECK (recorded_at >= executed_at),
        actor       TEXT NOT NULL CHECK (actor <> '')
    """,
    # Une transaction prouve au plus une exécution.
    "reconciliation": """
        portfolio_id UUID NOT NULL,
        reference    TEXT NOT NULL,
        proposal_id  UUID NOT NULL REFERENCES execution,
        actor        TEXT NOT NULL CHECK (actor <> ''),
        recorded_at  TIMESTAMPTZ NOT NULL,
        PRIMARY KEY (portfolio_id, reference),
        FOREIGN KEY (portfolio_id, reference) REFERENCES movement (portfolio_id, reference)
    """,
    "execution_closure": """
        proposal_id UUID PRIMARY KEY REFERENCES execution,
        reason      TEXT NOT NULL CHECK (reason <> ''),
        actor       TEXT NOT NULL CHECK (actor <> ''),
        recorded_at TIMESTAMPTZ NOT NULL
    """,
    "simulation_reset": """
        id           INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        portfolio_id UUID NOT NULL REFERENCES portfolio,
        reason       TEXT NOT NULL CHECK (reason <> ''),
        actor        TEXT NOT NULL CHECK (actor <> ''),
        occurred_at  TIMESTAMPTZ NOT NULL
    """,
}

CHECKS = {
    "execution": """
        IF NOT EXISTS (
            SELECT 1 FROM public.proposal p JOIN public.approval a ON a.proposal_id = p.id
             WHERE p.id = NEW.proposal_id
               AND (p.mode = 'PAPER') = (NEW.evidence = 'SIMULATED')
               AND NEW.executed_at >= date_trunc('minute', a.approved_at)
        ) THEN
            RAISE EXCEPTION 'execution : preuve ou date incompatible avec l''approbation';
        END IF;
        IF NEW.evidence = 'SIMULATED' AND (
            (SELECT h.halted FROM public.halt_event h ORDER BY h.id DESC LIMIT 1) IS TRUE
            OR NOT EXISTS (
                SELECT 1 FROM public.proposal p
                 WHERE p.id = NEW.proposal_id AND NEW.executed_at < p.valid_until
                   AND (NEW.quantity, NEW.price, NEW.costs)
                       = (p.quantity, p.limit_price, p.estimated_costs)
                   AND 'APPROVED' = (SELECT e.state FROM public.proposal_event e
                                      WHERE e.proposal_id = p.id ORDER BY e.sequence DESC LIMIT 1))
        ) THEN
            RAISE EXCEPTION 'execution : simulation différente de la proposition approuvée';
        END IF;
    """,
    "reconciliation": """
        IF NOT EXISTS (
            SELECT 1 FROM public.movement m
              JOIN public.proposal p ON p.portfolio_id = m.portfolio_id
               AND p.instrument_id = m.instrument_id AND p.account = m.account AND p.side = m.type
              JOIN public.approval a ON a.proposal_id = p.id
             WHERE p.id = NEW.proposal_id AND p.mode = 'REAL' AND m.category = 'TRADING'
               AND m.portfolio_id = NEW.portfolio_id AND m.reference = NEW.reference
               AND m.occurred_at >= date_trunc('minute', a.approved_at)
        ) THEN
            RAISE EXCEPTION 'reconciliation : transaction sans rapport avec la proposition';
        END IF;
    """,
}

PROPOSAL_EVENT = """
    CREATE OR REPLACE FUNCTION proposal_event_check() RETURNS trigger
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
        IF NEW.state = 'EXECUTED' AND NOT EXISTS (
            SELECT 1 FROM public.execution x WHERE x.proposal_id = NEW.proposal_id
        ) THEN
            RAISE EXCEPTION 'proposal_event : aucune exécution enregistrée';
        END IF;
        IF NEW.state = 'FAILED' AND NOT EXISTS (
            SELECT 1 FROM public.proposal p WHERE p.id = NEW.proposal_id AND p.mode = 'PAPER'
               AND NOT EXISTS (SELECT 1 FROM public.execution x WHERE x.proposal_id = p.id)
        ) THEN
            RAISE EXCEPTION 'proposal_event : seul un ordre simulé peut échouer';
        END IF;
        IF NEW.state IN ('PENDING_APPROVAL', 'APPROVED') AND (
            SELECT h.halted FROM public.halt_event h ORDER BY h.id DESC LIMIT 1
        ) THEN
            RAISE EXCEPTION 'proposal_event : arrêt d''urgence actif';
        END IF;
        IF NEW.state = 'APPROVED' AND NOT EXISTS (
            SELECT 1 FROM public.approval a JOIN public.proposal p ON p.id = a.proposal_id
             WHERE a.proposal_id = NEW.proposal_id AND NEW.occurred_at < p.valid_until
        ) THEN
            RAISE EXCEPTION 'proposal_event : aucune approbation signée et encore valable';
        END IF;
        IF NEW.state IN ('PENDING_APPROVAL', 'APPROVED') AND NOT EXISTS (
            SELECT 1 FROM public.risk_verdict v
              JOIN public.proposal p ON p.id = v.proposal_id
              JOIN public.risk_profile r ON r.version = v.profile_version
             WHERE v.proposal_id = NEW.proposal_id AND v.accepted
               AND (p.mode = 'PAPER'
                    OR (r.status = 'CONFIRMED' AND r.signature_id IS NOT NULL))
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
"""


def upgrade() -> None:
    for name, columns in TABLES.items():
        op.execute(f"CREATE TABLE {name} ({columns})")
        op.execute(f"""
            CREATE TRIGGER {name}_no_change BEFORE UPDATE OR DELETE OR TRUNCATE ON {name}
            FOR EACH STATEMENT EXECUTE FUNCTION append_only()
        """)
    for name, body in CHECKS.items():
        op.execute(f"""
            CREATE FUNCTION {name}_check() RETURNS trigger
            LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
            BEGIN {body} RETURN NEW; END $$
        """)
        op.execute(f"""
            CREATE TRIGGER {name}_matches BEFORE INSERT ON {name}
            FOR EACH ROW EXECUTE FUNCTION {name}_check()
        """)
    op.execute(PROPOSAL_EVENT)
    names = ", ".join(TABLES)
    op.execute(f"GRANT SELECT ON {names} TO ta_read, ta_propose, ta_approve, ta_worker")
    op.execute(f"GRANT INSERT ON {names} TO ta_approve")


def downgrade() -> None:
    raise NotImplementedError("L'historique ne se supprime pas : restaurer une sauvegarde.")
