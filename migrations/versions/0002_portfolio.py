"""Portefeuille : mouvements, qualifications et contrôles, tous en ajout seul."""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TABLES = {
    "portfolio": """
        id         UUID PRIMARY KEY,
        name       TEXT NOT NULL UNIQUE CHECK (name <> ''),
        kind       TEXT NOT NULL CHECK (kind IN ('REAL', 'PAPER')),
        source     TEXT NOT NULL,
        created_at TIMESTAMPTZ NOT NULL
    """,
    "instrument": """
        id          UUID PRIMARY KEY,
        asset_class TEXT NOT NULL CHECK (asset_class IN
            ('STOCK', 'FUND', 'CRYPTO', 'BOND', 'DERIVATIVE', 'PRIVATE_FUND')),
        symbol      TEXT NOT NULL UNIQUE,
        name        TEXT NOT NULL,
        CHECK (asset_class = 'CRYPTO' OR symbol ~ '^[A-Z]{2}[A-Z0-9]{9}[0-9]$')
    """,
    "import_batch": """
        id             UUID PRIMARY KEY,
        portfolio_id   UUID NOT NULL REFERENCES portfolio,
        file_digest    TEXT NOT NULL CHECK (file_digest ~ '^[0-9a-f]{64}$'),
        format_version TEXT NOT NULL,
        imported_at    TIMESTAMPTZ NOT NULL,
        row_count      INTEGER NOT NULL CHECK (row_count > 0),
        new_count      INTEGER NOT NULL CHECK (new_count BETWEEN 0 AND row_count),
        UNIQUE (portfolio_id, file_digest),
        UNIQUE (id, portfolio_id)
    """,
    "movement": """
        id                UUID PRIMARY KEY,
        portfolio_id      UUID NOT NULL REFERENCES portfolio,
        batch_id          UUID NOT NULL,
        external_id       TEXT NOT NULL CHECK (external_id <> ''),
        reference         TEXT NOT NULL CHECK (reference ~ '^[0-9a-f]{16}$'),
        occurred_at       TIMESTAMPTZ NOT NULL,
        account           TEXT NOT NULL,
        category          TEXT NOT NULL CHECK (category IN
            ('TRADING', 'CASH', 'CORPORATE_ACTION', 'DELIVERY')),
        type              TEXT NOT NULL,
        instrument_id     UUID REFERENCES instrument,
        quantity          NUMERIC(38, 18) NOT NULL,
        price             NUMERIC(38, 18) CHECK (price >= 0),
        currency          TEXT NOT NULL CHECK (currency ~ '^[A-Z]{3}$'),
        amount            NUMERIC(20, 8) NOT NULL,
        fee               NUMERIC(20, 8) NOT NULL,
        tax               NUMERIC(20, 8) NOT NULL,
        original_amount   NUMERIC(20, 8),
        original_currency TEXT CHECK (original_currency ~ '^[A-Z]{3}$'),
        fx_rate           NUMERIC(38, 18) CHECK (fx_rate >= 0),
        cost_amount       NUMERIC(20, 8) CHECK (cost_amount >= 0),
        cost_currency     TEXT CHECK (cost_currency ~ '^[A-Z]{3}$'),
        UNIQUE (portfolio_id, external_id, category, type),
        UNIQUE (portfolio_id, reference),
        FOREIGN KEY (batch_id, portfolio_id) REFERENCES import_batch (id, portfolio_id),
        CHECK ((original_amount IS NULL) = (original_currency IS NULL)),
        CHECK ((cost_amount IS NULL) = (cost_currency IS NULL)),
        CHECK (category <> 'CASH' OR quantity = 0),
        CHECK (category = 'CASH' OR instrument_id IS NOT NULL)
    """,
    "qualification": """
        portfolio_id  UUID NOT NULL,
        reference     TEXT NOT NULL,
        cost_amount   NUMERIC(20, 8) CHECK (cost_amount >= 0),
        cost_currency TEXT CHECK (cost_currency ~ '^[A-Z]{3}$'),
        note          TEXT NOT NULL,
        recorded_at   TIMESTAMPTZ NOT NULL,
        PRIMARY KEY (portfolio_id, reference),
        FOREIGN KEY (portfolio_id, reference) REFERENCES movement (portfolio_id, reference),
        CHECK ((cost_amount IS NULL) = (cost_currency IS NULL))
    """,
    "control_balance": """
        id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        portfolio_id UUID NOT NULL REFERENCES portfolio,
        account      TEXT NOT NULL,
        as_of        TIMESTAMPTZ NOT NULL,
        recorded_at  TIMESTAMPTZ NOT NULL,
        cash         NUMERIC(20, 8) NOT NULL,
        currency     TEXT NOT NULL CHECK (currency ~ '^[A-Z]{3}$')
    """,
    "control_position": """
        control_id BIGINT NOT NULL REFERENCES control_balance,
        symbol     TEXT NOT NULL,
        quantity   NUMERIC(38, 18) NOT NULL CHECK (quantity >= 0),
        PRIMARY KEY (control_id, symbol)
    """,
}
IMPORTED = "portfolio, instrument, import_batch, movement"
ANSWERED = "qualification, control_balance, control_position"


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION append_only() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog AS $$
        BEGIN
            RAISE EXCEPTION '% : ajout seul', TG_TABLE_NAME;
        END $$
    """)
    for name, columns in TABLES.items():
        op.execute(f"CREATE TABLE {name} ({columns})")
        op.execute(f"""
            CREATE TRIGGER {name}_no_change BEFORE UPDATE OR DELETE OR TRUNCATE ON {name}
            FOR EACH STATEMENT EXECUTE FUNCTION append_only()
        """)
    op.execute(
        f"GRANT SELECT ON {IMPORTED}, {ANSWERED} TO ta_read, ta_propose, ta_approve, ta_worker"
    )
    # L'import n'écrit que des mouvements ; les réponses humaines passent par le compte de la
    # console. Le compte des agents ne fait que lire.
    op.execute(f"GRANT INSERT ON {IMPORTED} TO ta_worker")
    op.execute(f"GRANT INSERT ON {ANSWERED} TO ta_approve")


def downgrade() -> None:
    raise NotImplementedError("L'historique ne se supprime pas : restaurer une sauvegarde.")
