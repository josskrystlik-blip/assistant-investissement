"""Données de marché : cotations confirmées et cours, en ajout seul et reliés à leur source."""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TABLES = {
    "source_snapshot": """
        id              UUID PRIMARY KEY,
        kind            TEXT NOT NULL CHECK (kind IN ('SEARCH', 'PRICES')),
        instrument_id   UUID NOT NULL REFERENCES instrument,
        provider        TEXT NOT NULL CHECK (provider <> ''),
        provider_symbol TEXT CHECK (provider_symbol <> ''),
        fetched_at      TIMESTAMPTZ NOT NULL,
        content_digest  TEXT NOT NULL CHECK (content_digest ~ '^[0-9a-f]{64}$'),
        CHECK ((kind = 'PRICES') = (provider_symbol IS NOT NULL))
    """,
    "listing_candidate": """
        snapshot_id     UUID NOT NULL REFERENCES source_snapshot,
        provider_symbol TEXT NOT NULL CHECK (provider_symbol <> ''),
        name            TEXT NOT NULL,
        currency        TEXT NOT NULL,
        PRIMARY KEY (snapshot_id, provider_symbol)
    """,
    "listing": """
        id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        instrument_id   UUID NOT NULL REFERENCES instrument,
        provider        TEXT NOT NULL CHECK (provider <> ''),
        provider_symbol TEXT NOT NULL CHECK (provider_symbol <> ''),
        confirmed_at    TIMESTAMPTZ NOT NULL
    """,
    "price_bar": """
        snapshot_id UUID NOT NULL REFERENCES source_snapshot,
        day         DATE NOT NULL,
        open        NUMERIC(38, 18) CHECK (open > 0),
        high        NUMERIC(38, 18) CHECK (high > 0),
        low         NUMERIC(38, 18) CHECK (low > 0),
        close       NUMERIC(38, 18) NOT NULL CHECK (close > 0),
        volume      NUMERIC(38, 0) CHECK (volume >= 0),
        split       NUMERIC(38, 18) NOT NULL CHECK (split > 0),
        PRIMARY KEY (snapshot_id, day)
    """,
}


def upgrade() -> None:
    for name, columns in TABLES.items():
        op.execute(f"CREATE TABLE {name} ({columns})")
        op.execute(f"""
            CREATE TRIGGER {name}_no_change BEFORE UPDATE OR DELETE OR TRUNCATE ON {name}
            FOR EACH STATEMENT EXECUTE FUNCTION append_only()
        """)
    op.execute("""
        CREATE INDEX source_snapshot_lookup
        ON source_snapshot (instrument_id, provider, provider_symbol, fetched_at)
    """)
    names = ", ".join(TABLES)
    op.execute(f"GRANT SELECT ON {names} TO ta_read, ta_propose, ta_approve, ta_worker")
    # Le compte relié à Internet propose une cotation ; seul celui de l'utilisateur la confirme.
    op.execute("GRANT INSERT ON source_snapshot, listing_candidate, price_bar TO ta_worker")
    op.execute("GRANT INSERT ON listing TO ta_approve")


def downgrade() -> None:
    raise NotImplementedError("L'historique ne se supprime pas : restaurer une sauvegarde.")
